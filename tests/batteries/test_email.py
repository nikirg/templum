import email
import socketserver
import threading
from collections.abc import Iterator
from email.message import Message

import pytest

from templum.batteries.integrations.email.exceptions import EmailNotSent
from templum.batteries.integrations.email.impl.fake import FakeEmailSender
from templum.batteries.integrations.email.impl.smtp import SmtpConfig, SmtpEmailSender
from templum.batteries.integrations.email.schemas import EmailAttachment, EmailMessage


class Delivery:
    def __init__(self) -> None:
        self.recipients: list[str] = []
        self.message: Message | None = None


class SmtpServer(socketserver.StreamRequestHandler):
    """Just enough SMTP to take one letter, without encryption."""

    delivery: Delivery

    def reply(self, line: str) -> None:
        self.wfile.write(f"{line}\r\n".encode())

    def handle(self) -> None:
        self.reply("220 test")
        while line := self.rfile.readline().decode().strip():
            command = line.split(" ", 1)[0].split(":", 1)[0].upper()
            if command == "EHLO":
                self.reply("250-test")
                self.reply("250 8BITMIME")
            elif command == "RCPT":
                address = line.split(":", 1)[1].split()[0]
                if "refused" in address:
                    self.reply("550 no such user")
                    continue
                self.delivery.recipients.append(address.strip("<>"))
                self.reply("250 ok")
            elif command == "DATA":
                self.reply("354 go on")
                data = b""
                while (chunk := self.rfile.readline()) != b".\r\n":
                    data += chunk
                self.delivery.message = email.message_from_bytes(data)
                self.reply("250 queued")
            elif command == "QUIT":
                self.reply("221 bye")
                return
            else:
                self.reply("250 ok")


def body(part: Message) -> str:
    payload = part.get_payload(decode=True)
    assert isinstance(payload, bytes)
    return payload.decode().strip()


@pytest.fixture
def server() -> Iterator[tuple[SmtpConfig, Delivery]]:
    delivery = Delivery()
    handler = type("Handler", (SmtpServer,), {"delivery": delivery})
    tcp = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=tcp.serve_forever, daemon=True).start()
    config = SmtpConfig(
        HOST="127.0.0.1",
        PORT=tcp.server_address[1],
        SECURITY="none",
        SENDER="billing@example.com",
    )
    yield config, delivery
    tcp.shutdown()
    tcp.server_close()


@pytest.mark.asyncio
async def test_smtp_sends_text_html_and_attachments(
    server: tuple[SmtpConfig, Delivery],
) -> None:
    config, delivery = server

    await SmtpEmailSender(config).send(
        EmailMessage(
            to=["ann@example.com"],
            cc=["bob@example.com"],
            bcc=["audit@example.com"],
            subject="Claim A-1 paid",
            text="Paid.",
            html="<p>Paid.</p>",
            attachments=[
                EmailAttachment(
                    filename="eob.pdf", content_type="application/pdf", content=b"%PDF"
                )
            ],
        )
    )

    message = delivery.message
    assert message is not None
    assert delivery.recipients == [
        "ann@example.com",
        "bob@example.com",
        "audit@example.com",
    ]
    assert message["From"] == "billing@example.com"
    assert message["Bcc"] is None
    parts = {part.get_content_type(): part for part in message.walk()}
    assert body(parts["text/plain"]) == "Paid."
    assert body(parts["text/html"]) == "<p>Paid.</p>"
    assert parts["application/pdf"].get_filename() == "eob.pdf"


@pytest.mark.asyncio
async def test_a_refused_letter_raises_email_not_sent(
    server: tuple[SmtpConfig, Delivery],
) -> None:
    config, _ = server
    sender = SmtpEmailSender(config)
    letter = EmailMessage(to=["refused@example.com"], subject="Hi", text="Hi")

    with pytest.raises(EmailNotSent):
        await sender.send(letter)
    with pytest.raises(EmailNotSent):
        await SmtpEmailSender(config.model_copy(update={"PORT": 1})).send(letter)


@pytest.mark.asyncio
async def test_fake_keeps_the_letters() -> None:
    sender = FakeEmailSender()

    await sender.send(EmailMessage(to=["ann@example.com"], subject="Hi", text="Hi"))

    assert [letter.subject for letter in sender.sent] == ["Hi"]
