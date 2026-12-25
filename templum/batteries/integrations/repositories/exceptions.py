class ItemNotFound(Exception):
    """There is no stored item to update."""


class ItemAlreadyExists(Exception):
    """A stored item already has a value that must be unique."""
