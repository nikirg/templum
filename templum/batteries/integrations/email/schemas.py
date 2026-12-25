from pydantic import BaseModel, Field


class EmailAttachment(BaseModel):
    filename: str
    content_type: str
    content: bytes


class EmailMessage(BaseModel):
    """A letter: ``text`` always, ``html`` as its richer alternative.
    ``sender`` empty → the sender's default address."""

    to: list[str]
    subject: str
    text: str
    html: str | None = None
    cc: list[str] = Field(default_factory=list)
    bcc: list[str] = Field(default_factory=list)
    reply_to: str | None = None
    sender: str | None = None
    attachments: list[EmailAttachment] = Field(default_factory=list)
