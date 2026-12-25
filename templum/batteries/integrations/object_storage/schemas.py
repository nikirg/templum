from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class StoredObject:
    key: str
    content: bytes
    content_type: str | None
