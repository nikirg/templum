from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from botocore.exceptions import ClientError
from moto import mock_aws
from pydantic import SecretStr

from templum import ObjectNotFound
from templum.batteries.s3 import S3Client, S3Config, S3ObjectStorage

CONFIG = S3Config(ACCESS_KEY_ID="test", SECRET_ACCESS_KEY=SecretStr("test"))


@pytest_asyncio.fixture
async def client() -> AsyncGenerator[S3Client]:
    with mock_aws():
        client = S3Client(CONFIG)
        await client.init()
        client.boto3_client.create_bucket(Bucket="documents")
        yield client
        await client.dispose()


@pytest.mark.asyncio
async def test_object_is_stored_with_its_type_and_replaced(client: S3Client) -> None:
    storage = S3ObjectStorage(client, "documents")

    await storage.put("a.pdf", b"old", "text/plain")
    await storage.put("a.pdf", b"%PDF", "application/pdf")

    assert await storage.get("a.pdf") == b"%PDF"
    head = client.boto3_client.head_object(Bucket="documents", Key="a.pdf")
    assert head["ContentType"] == "application/pdf"


@pytest.mark.asyncio
async def test_deleted_object_is_missing(client: S3Client) -> None:
    storage = S3ObjectStorage(client, "documents")
    await storage.put("a.txt", b"hi", "text/plain")
    assert await storage.exists("a.txt")

    await storage.delete("a.txt")
    await storage.delete("a.txt")

    assert not await storage.exists("a.txt")
    with pytest.raises(ObjectNotFound, match=r"a\.txt"):
        await storage.get("a.txt")


@pytest.mark.asyncio
async def test_missing_bucket_is_not_taken_for_a_missing_object(
    client: S3Client,
) -> None:
    with pytest.raises(ClientError, match="NoSuchBucket"):
        await S3ObjectStorage(client, "no-such-bucket").get("a.txt")


@pytest.mark.asyncio
async def test_client_outside_the_setup_says_what_is_wrong() -> None:
    with pytest.raises(RuntimeError, match="register it in the setup"):
        await S3ObjectStorage(S3Client(CONFIG), "documents").get("a.txt")
