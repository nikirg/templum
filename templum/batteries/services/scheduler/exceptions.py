class ScheduleNotFound(Exception): ...


class UnknownScheduledTask(Exception):
    """No task of this name was given to the scheduler."""
