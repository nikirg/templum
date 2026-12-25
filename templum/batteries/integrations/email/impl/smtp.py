import asyncio
import smtplib
from email.message import EmailMessage as MimeMessage
from typing import Literal

from pydantic import BaseModel, Field, SecretStr

from templum.batteries.integrations.email.base import BaseEmailSender
from templum.batteries.integrations.email.exceptions import EmailNotSent
from templum.batteries.integrations.email.schemas import EmailMessage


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


class SmtpEmailSender(BaseEmailSender):
    """Sends through an SMTP server, a connection per letter, in a thread."""

    def __init__(self, config: SmtpConfig) -> None:
        self._config = config

    async def send(self, message: EmailMessage) -> None:
        mime = self._mime(message)
        # Bcc goes to the envelope only, never to the headers.
        recipients = [*message.to, *message.cc, *message.bcc]
        try:
            await asyncio.to_thread(self._send, mime, recipients)
        except (smtplib.SMTPException, OSError) as error:
            raise EmailNotSent(f"{message.subject!r}: {error}") from error

    def _mime(self, message: EmailMessage) -> MimeMessage:
        mime = MimeMessage()
        mime["From"] = message.sender or self._config.SENDER
        mime["To"] = ", ".join(message.to)
        if message.cc:
            mime["Cc"] = ", ".join(message.cc)
        if message.reply_to:
            mime["Reply-To"] = message.reply_to
        mime["Subject"] = message.subject
        mime.set_content(message.text)
        if message.html is not None:
            mime.add_alternative(message.html, subtype="html")
        for attachment in message.attachments:
            maintype, _, subtype = attachment.content_type.partition("/")
            mime.add_attachment(
                attachment.content,
                maintype=maintype,
                subtype=subtype or "octet-stream",
                filename=attachment.filename,
            )
        return mime

    def _send(self, mime: MimeMessage, recipients: list[str]) -> None:
        config = self._config
        smtp_type = smtplib.SMTP_SSL if config.SECURITY == "tls" else smtplib.SMTP
        with smtp_type(
            config.HOST, config.PORT, timeout=config.TIMEOUT_SECONDS
        ) as smtp:
            if config.SECURITY == "starttls":
                smtp.starttls()
            if config.USERNAME is not None and config.PASSWORD is not None:
                smtp.login(config.USERNAME, config.PASSWORD.get_secret_value())
            smtp.send_message(mime, to_addrs=recipients)
