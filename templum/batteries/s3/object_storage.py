import asyncio

from botocore.exceptions import ClientError

from templum.batteries.s3.client import S3Client
from templum.runtime.object_storage.base import BaseObjectStorage
from templum.runtime.object_storage.errors import ObjectNotFound


class S3ObjectStorage(BaseObjectStorage):
    """The objects of one bucket, which must exist already."""

    def __init__(self, client: S3Client, bucket: str) -> None:
        self._client = client
        self._bucket = bucket

    async def put(self, key: str, content: bytes, content_type: str) -> None:
        await asyncio.to_thread(
            self._client.boto3_client.put_object,
            Bucket=self._bucket,
            Key=key,
            Body=content,
            ContentType=content_type,
        )

    async def get(self, key: str) -> bytes:
        try:
            return await asyncio.to_thread(self._read, key)
        except ClientError as error:
            if _is_missing_object(error):
                raise ObjectNotFound(key) from error
            raise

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

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(
            self._client.boto3_client.delete_object, Bucket=self._bucket, Key=key
        )

    def _read(self, key: str) -> bytes:
        response = self._client.boto3_client.get_object(Bucket=self._bucket, Key=key)
        with response["Body"] as body:
            return body.read()


def _is_missing_object(error: ClientError) -> bool:
    # HEAD has no body to name the reason in, so its code is the bare status.
    return error.response.get("Error", {}).get("Code") in {"NoSuchKey", "404"}
