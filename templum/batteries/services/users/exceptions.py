class UserNotFound(Exception): ...


class EmailTaken(Exception):
    """A user with this email already exists."""


class WrongCredentials(Exception):
    """No enabled user has this email and password."""


class InvalidUserToken(Exception):
    """The token is unknown or expired, or its user is disabled."""


class UserTokenNotFound(Exception): ...
