"""Sending email. A client like the product's own: handlers depend on
``BaseEmailSender``, the setup creates ``SmtpEmailSender(config.SMTP)``,
tests use ``FakeEmailSender``.
"""

from templum.batteries.email.base import BaseEmailSender, EmailAttachment, EmailMessage
from templum.batteries.email.config import SmtpConfig
from templum.batteries.email.errors import EmailNotSent
from templum.batteries.email.fake import FakeEmailSender
from templum.batteries.email.smtp import SmtpEmailSender

__all__ = [
    "BaseEmailSender",
    "EmailAttachment",
    "EmailMessage",
    "EmailNotSent",
    "FakeEmailSender",
    "SmtpConfig",
    "SmtpEmailSender",
]
