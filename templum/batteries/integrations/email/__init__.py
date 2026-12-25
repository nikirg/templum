"""Sending email. Services take ``BaseEmailSender``, the setup creates
``SmtpEmailSender(config.SMTP)`` of ``impl.smtp``, tests use ``FakeEmailSender``
of ``impl.fake``.
"""
