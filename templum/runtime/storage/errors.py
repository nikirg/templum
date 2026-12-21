class TransactionConflict(Exception):
    """The database refused a transaction because a concurrent one changed what
    it read or wrote; nothing was written. Repeating the whole transaction
    usually succeeds: the api answers 409 so the client repeats it."""
