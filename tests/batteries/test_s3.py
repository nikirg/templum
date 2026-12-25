from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from botocore.exceptions import ClientError
from moto import mock_aws
from pydantic import SecretStr

from templum import ObjectNotFound, StoredObject
from templum.batteries.integrations.connections.s3 import S3Client, S3Config
from templum.batteries.integrations.object_storage.impl.s3 import S3ObjectStorage

CONFIG = S3Config(
    BUCKET="documents",
    CREATE_BUCKET=True,
    ACCESS_KEY_ID="test",
    SECRET_ACCESS_KEY=SecretStr("test"),
)


@pytest_asyncio.fixture
async def client() -> AsyncGenerator[S3Client]:
    with mock_aws():
        client = S3Client(CONFIG)
        await client.init()
        yield client
        await client.dispose()


@pytest.mark.asyncio
async def test_object_is_stored_with_its_type_and_replaced(client: S3Client) -> None:
    storage = S3ObjectStorage(client)

    await storage.put("a.pdf", b"old", "text/plain")
    await storage.put("a.pdf", b"%PDF", "application/pdf")

    assert await storage.get("a.pdf") == StoredObject(
        "a.pdf", b"%PDF", "application/pdf"
    )


@pytest.mark.asyncio
async def test_deleted_object_is_missing(client: S3Client) -> None:
    storage = S3ObjectStorage(client)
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
        await S3ObjectStorage(S3Client(CONFIG)).get("a.txt")


@pytest.mark.asyncio
async def test_a_part_is_read_as_a_slice(client: S3Client) -> None:
    storage = S3ObjectStorage(client)
    await storage.put("a.txt", b"0123456789")

    slices = [(2, 5), (0, 1), (8, 100), (10, 12), (50, 60), (5, 5)]
    read = [await storage.get_range("a.txt", *one) for one in slices]

    assert read == [b"0123456789"[start:end] for start, end in slices]
    with pytest.raises(ObjectNotFound):
        await storage.get_range("b.txt", 0, 1)


@pytest.mark.asyncio
async def test_a_folder_is_listed_and_deleted_alone(
    client: S3Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(S3ObjectStorage, "_DELETE_BATCH", 2)
    storage = S3ObjectStorage(client)
    for key in ("a/1", "a/2", "a/b/3", "ab/1"):
        await storage.put(key, b"x")

    assert await storage.list_keys("a/") == ["a/1", "a/2", "a/b/3"]
    assert await storage.list_keys("", limit=2) == ["a/1", "a/2"]
    await storage.delete_under("a/")
    await storage.delete_under("a/")

    assert await storage.list_keys("") == ["ab/1"]
    with pytest.raises(ValueError, match="whole bucket"):
        await storage.delete_under("")


@pytest.mark.asyncio
@pytest.mark.parametrize("region", ["us-east-1", "eu-west-1"])
async def test_the_bucket_is_made_once_and_only_when_asked(region: str) -> None:
    with mock_aws():
        wanted = CONFIG.model_copy(update={"REGION": region})
        silent = wanted.model_copy(update={"CREATE_BUCKET": False})
        names: list[list[str]] = []
        for config in (silent, wanted, wanted):
            client = S3Client(config)
            await client.init()
            listed = client.boto3_client.list_buckets()["Buckets"]
            names.append([bucket["Name"] for bucket in listed])
            await client.dispose()

    assert names == [[], ["documents"], ["documents"]]
