import asyncio
from pathlib import Path

from templum.batteries.files.base import BaseFileStorage, StoredFile


class LocalFileStorage(BaseFileStorage):
    """Files in a local directory, for local runs and single-server products.
    A key is a relative path inside ``root``."""

    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    async def put(self, key: str, content: bytes, content_type: str) -> StoredFile:
        path = self._path(key)
        await asyncio.to_thread(_write_bytes, path, content)
        return StoredFile(key=key, size=len(content), content_type=content_type)

    async def get(self, key: str) -> bytes:
        return await asyncio.to_thread(self._path(key).read_bytes)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._path(key).unlink, missing_ok=True)

    async def exists(self, key: str) -> bool:
        return await asyncio.to_thread(self._path(key).is_file)

    def _path(self, key: str) -> Path:
        path = (self._root / key).resolve()
        if not path.is_relative_to(self._root) or path == self._root:
            raise ValueError(f"file key {key!r} points outside the storage")
        return path


def _write_bytes(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
