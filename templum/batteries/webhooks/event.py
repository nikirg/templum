from datetime import datetime
from typing import Any

from pydantic import BaseModel


class WebhookEvent(BaseModel):
    """The body of a webhook request: ``type`` is ``<entity>.<operation>``
    (``claim.updated``), ``data`` the entity as the write left it (as it was
    before, for a delete)."""

    type: str
    timestamp: datetime
    changed_fields: list[str]
    data: dict[str, Any]
