class TransactionConflict(Exception):
    """The database refused a transaction because a concurrent one changed what
    it read or wrote; nothing was written. Repeating the whole transaction
    usually succeeds: the api answers 409 so the client repeats it."""


class ReferenceViolation(Exception):
    """A row names a row that does not exist, or a row still named was deleted;
    nothing was written: the api answers 422."""
