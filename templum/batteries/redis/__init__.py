"""Redis as a database of entities that are written and read often
(presence, typing, live counters), next to Postgres. Needs the ``redis``
extra (``templum[redis]``).

``Repository(Presence, RedisDatabase(client), run_service)``: the runs of
its writes stay in the database of the run service. A retention on such an
entity is a Redis expiry: by ``created_at`` or ``updated_at``, without
``where`` and ``run_handlers``.
"""

from templum.batteries.redis.database import RedisDatabase

__all__ = ["RedisDatabase"]
