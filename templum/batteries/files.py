"""File storage: the bytes of files, kept outside the database.

Entities keep the ``key`` of a file; handlers and the api put and get the
bytes through ``FileStorage``. Missing files raise ``FileNotFoundError``.
"""

import asyncio
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel


class StoredFile(BaseModel):
    key: str
    size: int
    content_type: str


class FileStorage(ABC):
    @abstractmethod
    async def put(self, key: str, content: bytes, content_type: str) -> StoredFile: ...

    @abstractmethod
    async def get(self, key: str) -> bytes: ...

    @abstractmethod
    async def delete(self, key: str) -> None:
        """Delete the file; deleting a missing file does nothing."""

    @abstractmethod
    async def exists(self, key: str) -> bool: ...


class LocalFileStorage(FileStorage):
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


class S3Client(Protocol):
    """The part of a boto3 S3 client the storage uses."""

    def put_object(self, **kwargs: Any) -> Any: ...

    def get_object(self, **kwargs: Any) -> Any: ...

    def delete_object(self, **kwargs: Any) -> Any: ...

    def head_object(self, **kwargs: Any) -> Any: ...


class S3FileStorage(FileStorage):
    """Files in an S3-compatible bucket. Takes a boto3 S3 client made by the
    product (``boto3.client("s3", ...)``), whose calls run in a thread."""

    def __init__(self, client: S3Client, bucket: str) -> None:
        self._client = client
        self._bucket = bucket

    async def put(self, key: str, content: bytes, content_type: str) -> StoredFile:
        await asyncio.to_thread(
            self._client.put_object,
            Bucket=self._bucket,
            Key=key,
            Body=content,
            ContentType=content_type,
        )
        return StoredFile(key=key, size=len(content), content_type=content_type)

    async def get(self, key: str) -> bytes:
        try:
            response = await asyncio.to_thread(
                self._client.get_object, Bucket=self._bucket, Key=key
            )
        except Exception as error:
            if _is_missing(error):
                raise FileNotFoundError(key) from error
            raise
        return await asyncio.to_thread(response["Body"].read)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(
            self._client.delete_object, Bucket=self._bucket, Key=key
        )

    async def exists(self, key: str) -> bool:
        try:
            await asyncio.to_thread(
                self._client.head_object, Bucket=self._bucket, Key=key
            )
        except Exception as error:
            if _is_missing(error):
                return False
            raise
        return True


def _is_missing(error: Exception) -> bool:
    response = getattr(error, "response", None)
    code = response.get("Error", {}).get("Code") if isinstance(response, dict) else None
    return code in {"404", "NoSuchKey", "NotFound"}
