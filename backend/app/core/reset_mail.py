import logging
import smtplib
import ssl
from email.message import EmailMessage

from app.core.config import Settings

logger = logging.getLogger(__name__)


def send_reset_email(settings: Settings, address: str, url: str) -> None:
    message = EmailMessage()
    message["Subject"] = "P & P Associates password reset"
    message["From"] = settings.smtp_from
    message["To"] = address
    message.set_content(
        f"Use this link within 20 minutes to reset your password:\n\n{url}\n\n"
        "If you did not ask for a password reset, you can ignore this email."
    )
    try:
        with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=10,
                              context=ssl.create_default_context()) as client:
            if settings.smtp_username and settings.smtp_password:
                client.login(settings.smtp_username, settings.smtp_password.get_secret_value())
            client.send_message(message)
    except (OSError, smtplib.SMTPException, ValueError):
        logger.warning("Password reset email delivery failed.")
