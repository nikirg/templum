class TaskNotFound(Exception): ...


class TaskCannotBeRetried(Exception):
    """Only a failed or a cancelled task can be retried."""
