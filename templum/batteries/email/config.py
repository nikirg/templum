from typing import Literal

from pydantic import BaseModel, Field, SecretStr


class SmtpConfig(BaseModel):
    """The mail server and the default sender. Nested in the product's
    settings (``SMTP: SmtpConfig``), it is read from its env
    (``SMTP__HOST``). ``SECURITY``: ``starttls`` upgrades a plain connection
    (port 587), ``tls`` connects encrypted (port 465), ``none`` is for local
    test servers only."""

    HOST: str
    PORT: int = Field(default=587, ge=1, le=65535)
    SECURITY: Literal["starttls", "tls", "none"] = "starttls"
    USERNAME: str | None = None
    PASSWORD: SecretStr | None = None
    SENDER: str
    TIMEOUT_SECONDS: float = Field(default=10, gt=0)
