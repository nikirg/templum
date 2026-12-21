"""Signing as the Standard Webhooks specification says
(https://www.standardwebhooks.com), so receivers can verify with its
libraries: ``webhook-id``, ``webhook-timestamp`` and ``webhook-signature``
headers, the signature an HMAC-SHA256 of ``{id}.{timestamp}.{body}``."""

import base64
import hashlib
import hmac
import secrets
from datetime import datetime

_SECRET_PREFIX = "whsec_"


def new_secret() -> str:
    return _SECRET_PREFIX + base64.b64encode(secrets.token_bytes(24)).decode()


def signed_headers(
    secret: str, message_id: str, timestamp: datetime, body: bytes
) -> dict[str, str]:
    seconds = str(int(timestamp.timestamp()))
    key = base64.b64decode(secret.removeprefix(_SECRET_PREFIX))
    signed = f"{message_id}.{seconds}.".encode() + body
    digest = hmac.new(key, signed, hashlib.sha256).digest()
    return {
        "content-type": "application/json",
        "webhook-id": message_id,
        "webhook-timestamp": seconds,
        "webhook-signature": "v1," + base64.b64encode(digest).decode(),
    }
