from templum.batteries.integrations.email.base import BaseEmailSender
from templum.batteries.integrations.email.schemas import EmailMessage


class FakeEmailSender(BaseEmailSender):
    """Keeps the letters in ``sent`` instead of sending them, for tests."""

    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []

    async def send(self, message: EmailMessage) -> None:
        self.sent.append(message)
