"""Key-value storage: values and lists under string keys, with expiry.

``RedisKeyValueStore`` needs the ``redis`` extra (``templum[redis]``) and is
imported from ``templum.batteries.key_value.redis``. ``KeyValueRunOutputStore``
keeps run outputs in any of the stores: ``RunService(database,
KeyValueRunOutputStore(RedisKeyValueStore(client)))``.
"""

from templum.batteries.key_value.base import BaseKeyValueStore
from templum.batteries.key_value.memory import MemoryKeyValueStore
from templum.batteries.key_value.run_output import KeyValueRunOutputStore

__all__ = ["BaseKeyValueStore", "KeyValueRunOutputStore", "MemoryKeyValueStore"]
