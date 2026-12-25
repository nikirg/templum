import asyncio
from typing import Any

import boto3
from botocore.config import Config

from templum.batteries.s3.config import S3Config
from templum.runtime.dependencies.base import BaseDependency


class S3Client(BaseDependency):
    """The connection to S3, shared by the storages of all buckets."""

    def __init__(self, config: S3Config) -> None:
        self._config = config
        self._boto3_client: Any = None

    async def init(self) -> None:
        self._boto3_client = await asyncio.to_thread(self._create_boto3_client)

    async def dispose(self) -> None:
        if self._boto3_client is not None:
            await asyncio.to_thread(self._boto3_client.close)
            self._boto3_client = None

    @property
    def boto3_client(self) -> Any:
        """For what ``S3ObjectStorage`` does not do. Its calls block: run them
        in ``asyncio.to_thread``."""
        if self._boto3_client is None:
            raise RuntimeError("S3Client is not initialized: register it in the setup")
        return self._boto3_client

    def _create_boto3_client(self) -> Any:
        secret = self._config.SECRET_ACCESS_KEY
        # A session of its own: the default one of boto3 is not thread-safe.
        return boto3.session.Session().client(
            "s3",
            endpoint_url=self._config.ENDPOINT_URL,
            region_name=self._config.REGION,
            aws_access_key_id=self._config.ACCESS_KEY_ID,
            aws_secret_access_key=secret.get_secret_value() if secret else None,
            # Some S3-compatible storages refuse the checksums boto3 adds.
            config=Config(
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )
