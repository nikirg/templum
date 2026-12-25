from pydantic import BaseModel, SecretStr


class S3Config(BaseModel):
    """Nested in the product's settings (``S3: S3Config``), it is read from
    its env (``S3__ENDPOINT_URL``). Without ``ENDPOINT_URL`` it is AWS;
    without keys they are looked up the way boto3 does (env, IAM role)."""

    ENDPOINT_URL: str | None = None
    REGION: str = "us-east-1"
    ACCESS_KEY_ID: str | None = None
    SECRET_ACCESS_KEY: SecretStr | None = None
