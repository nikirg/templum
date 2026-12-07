class WriteRejected(Exception):
    """Raised by a transactional handler to reject the write it reacts to: the
    whole transaction rolls back and the api answers 422."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class EntityNotFound(Exception):
    """The entity to update or delete does not exist: the api answers 404."""


class EntityBusy(Exception):
    """A user tried to update or delete an entity while a handler is running on
    it: the api answers 409. Runs write freely."""


class AccessDenied(Exception):
    """The access policy of the entity refused the caller: the api answers 403."""
