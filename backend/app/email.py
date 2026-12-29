"""SMTP delivery for account verification and password reset messages."""
import smtplib
import ssl
from email.message import EmailMessage

from .config import settings


def send_account_link(recipient: str, subject: str, url: str) -> bool:
    required = (
        settings.smtp_host,
        settings.smtp_from_email,
    )
    if not all(required):
        return False
    if settings.app_env == "production" and not settings.smtp_use_tls:
        raise smtplib.SMTPException("SMTP TLS is required in production")
    if bool(settings.smtp_username) != bool(settings.smtp_password):
        raise smtplib.SMTPException("SMTP username and password must both be configured")

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.smtp_from_email
    message["To"] = recipient
    message.set_content(
        f"Use this one-time link within 30 minutes:\n\n{url}\n\n"
        "If you did not request this, you can ignore this email."
    )
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as server:
        if settings.smtp_use_tls:
            server.starttls(context=ssl.create_default_context())
        if settings.smtp_username:
            server.login(settings.smtp_username, settings.smtp_password)
        server.send_message(message)
    return True
