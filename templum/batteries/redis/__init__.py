"""Key-value stores and locks in Redis and what speaks its protocol (Valkey,
KeyDB, kvrocks). Needs the ``redis`` extra (``templum[redis]``).

The setup creates and registers one ``RedisClient(config.REDIS)`` and passes
it to whatever uses Redis.
"""

from templum.batteries.redis.client import RedisClient
from templum.batteries.redis.config import RedisConfig
from templum.batteries.redis.key_value import RedisKeyValueStore
from templum.batteries.redis.locks import RedisLocks

__all__ = ["RedisClient", "RedisConfig", "RedisKeyValueStore", "RedisLocks"]
