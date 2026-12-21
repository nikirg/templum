from templum.runtime.entities.access import Principal


class UserPrincipal(Principal):
    """A caller with roles: a ``User`` signed in with a password, or the
    subject of a JWT of an identity provider."""

    roles: frozenset[str]
