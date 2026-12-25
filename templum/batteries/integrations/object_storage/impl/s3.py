import asyncio
from itertools import batched, islice
from typing import Any

from templum.batteries.integrations.connections.s3 import S3Client
from templum.batteries.integrations.object_storage.base import BaseObjectStorage
from templum.batteries.integrations.object_storage.exceptions import ObjectNotFound
from templum.batteries.integrations.object_storage.schemas import StoredObject
from templum.runtime.extras import needs_extra

with needs_extra("s3", "botocore"):
    from botocore.exceptions import ClientError


class S3ObjectStorage(BaseObjectStorage):
    """The objects of one bucket: that of the config unless another is named,
    which must exist already."""

    _DELETE_BATCH = 1_000  # S3 takes no more at once.

    def __init__(self, client: S3Client, bucket: str | None = None) -> None:
        self._client = client
        self._bucket = bucket or client.bucket

    async def put(
        self, key: str, content: bytes, content_type: str | None = None
    ) -> None:
        extra = {} if content_type is None else {"ContentType": content_type}
        await asyncio.to_thread(
            self._client.boto3_client.put_object,
            Bucket=self._bucket,
            Key=key,
            Body=content,
            **extra,
        )

    async def get(self, key: str) -> StoredObject:
        return await asyncio.to_thread(self._read, key)

    async def get_range(self, key: str, start: int, end: int) -> bytes:
        if start < 0:
            raise ValueError("a range is counted from the beginning")
        if end <= start:
            return b""
        try:
            # The last byte is included.
            found = await asyncio.to_thread(
                self._read, key, Range=f"bytes={start}-{end - 1}"
            )
        except ClientError as error:
            if _get_code(error) in {"InvalidRange", "416"}:
                return b""  # It begins past the end of the object.
            raise
        return found.content

    async def exists(self, key: str) -> bool:
        try:
            await asyncio.to_thread(
                self._client.boto3_client.head_object, Bucket=self._bucket, Key=key
            )
        except ClientError as error:
            if _is_missing_object(error):
                return False
            raise
        return True

    async def list_keys(self, prefix: str, limit: int | None = None) -> list[str]:
        return await asyncio.to_thread(self._list, prefix, limit)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(
            self._client.boto3_client.delete_object, Bucket=self._bucket, Key=key
        )

    async def delete_under(self, prefix: str) -> None:
        if not prefix:
            raise ValueError("an empty prefix would delete the whole bucket")
        keys = await self.list_keys(prefix)
        for batch in batched(keys, self._DELETE_BATCH):
            await asyncio.to_thread(self._delete_batch, batch)

    def _read(self, key: str, **extra: Any) -> StoredObject:
        try:
            response = self._client.boto3_client.get_object(
                Bucket=self._bucket, Key=key, **extra
            )
        except ClientError as error:
            if _is_missing_object(error):
                raise ObjectNotFound(key) from error
            raise
        with response["Body"] as body:
            return StoredObject(key, body.read(), response.get("ContentType"))

    def _list(self, prefix: str, limit: int | None) -> list[str]:
        pages = self._client.boto3_client.get_paginator("list_objects_v2").paginate(
            Bucket=self._bucket,
            Prefix=prefix,
            PaginationConfig={"PageSize": min(limit or 1_000, 1_000)},
        )
        keys = (item["Key"] for page in pages for item in page.get("Contents", []))
        return list(islice(keys, limit))

    def _delete_batch(self, keys: tuple[str, ...]) -> None:
        answer = self._client.boto3_client.delete_objects(
            Bucket=self._bucket,
            Delete={"Objects": [{"Key": key} for key in keys], "Quiet": True},
        )
        # Refusals of single objects come in an answer that is a success.
        if errors := answer.get("Errors"):
            raise RuntimeError(f"{len(errors)} objects not deleted: {errors[0]}")


def _is_missing_object(error: ClientError) -> bool:
    # HEAD has no body to name the reason in, so its code is the bare status.
    return _get_code(error) in {"NoSuchKey", "404"}


def _get_code(error: ClientError) -> str | None:
    return error.response.get("Error", {}).get("Code")
