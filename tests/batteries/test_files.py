import io
from pathlib import Path
from typing import Any, ClassVar

import pytest

from templum.batteries.files import LocalFileStorage, S3FileStorage


@pytest.mark.asyncio
async def test_local_storage_puts_gets_and_deletes(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)

    stored = await storage.put("claims/c-1.pdf", b"%PDF", "application/pdf")

    assert stored.size == 4
    assert await storage.get("claims/c-1.pdf") == b"%PDF"
    await storage.delete("claims/c-1.pdf")
    assert not await storage.exists("claims/c-1.pdf")
    with pytest.raises(FileNotFoundError):
        await storage.get("claims/c-1.pdf")


@pytest.mark.asyncio
async def test_local_storage_refuses_keys_outside_root(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path / "files")

    with pytest.raises(ValueError):
        await storage.put("../secret", b"", "text/plain")


class MissingKey(Exception):
    response: ClassVar = {"Error": {"Code": "NoSuchKey"}}


class FakeS3Client:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put_object(self, **kwargs: Any) -> None:
        self.objects[kwargs["Key"]] = kwargs["Body"]

    def get_object(self, **kwargs: Any) -> dict[str, Any]:
        if kwargs["Key"] not in self.objects:
            raise MissingKey
        return {"Body": io.BytesIO(self.objects[kwargs["Key"]])}

    def delete_object(self, **kwargs: Any) -> None:
        self.objects.pop(kwargs["Key"], None)

    def head_object(self, **kwargs: Any) -> None:
        if kwargs["Key"] not in self.objects:
            raise MissingKey


@pytest.mark.asyncio
async def test_s3_storage_maps_missing_keys() -> None:
    storage = S3FileStorage(FakeS3Client(), "bucket")

    await storage.put("a.txt", b"hi", "text/plain")

    assert await storage.get("a.txt") == b"hi"
    assert await storage.exists("a.txt")
    await storage.delete("a.txt")
    assert not await storage.exists("a.txt")
    with pytest.raises(FileNotFoundError):
        await storage.get("a.txt")
