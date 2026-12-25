import asyncio
from typing import Any

from pydantic import BaseModel, SecretStr

from templum.runtime.extras import needs_extra
from templum.runtime.service import BaseService

with needs_extra("s3", "boto3", "botocore"):
    import boto3
    from botocore.config import Config
    from botocore.exceptions import ClientError


class S3Config(BaseModel):
    """Nested in the product's settings (``S3: S3Config``), it is read from
    its env (``S3__BUCKET``). Without ``ENDPOINT_URL`` it is AWS; without keys
    they are looked up the way boto3 does (env, IAM role)."""

    BUCKET: str
    CREATE_BUCKET: bool = False
    """Make the bucket at the start when there is none: for a storage of one's
    own, such as MinIO."""
    ENDPOINT_URL: str | None = None
    REGION: str = "us-east-1"
    ACCESS_KEY_ID: str | None = None
    SECRET_ACCESS_KEY: SecretStr | None = None


class S3Client(BaseService):
    """The connections to S3, one client for the whole app."""

    _CONNECTIONS = 32  # as many as asyncio has threads for the calls

    def __init__(self, config: S3Config) -> None:
        self.bucket = config.BUCKET
        self._config = config
        self._boto3_client: Any = None

    async def init(self) -> None:
        client = await asyncio.to_thread(self._create_boto3_client)
        if self._config.CREATE_BUCKET:
            try:
                await asyncio.to_thread(self._create_bucket, client)
            except BaseException:
                await asyncio.to_thread(client.close)
                raise
        self._boto3_client = client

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
                max_pool_connections=self._CONNECTIONS,
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )

    def _create_bucket(self, client: Any) -> None:
        try:
            client.head_bucket(Bucket=self.bucket)
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") not in {
                "404",
                "NoSuchBucket",
            }:
                raise
        else:
            return
        region = self._config.REGION
        # The default region is refused when it is named.
        extra: dict[str, Any] = (
            {}
            if region == "us-east-1"
            else {"CreateBucketConfiguration": {"LocationConstraint": region}}
        )
        try:
            client.create_bucket(Bucket=self.bucket, **extra)
        except client.exceptions.BucketAlreadyOwnedByYou:
            pass  # Another process has just created it.
