import logging
from email.message import EmailMessage

import aiosmtplib

from .config import get_settings

log = logging.getLogger(__name__)


async def send_mail(to: str, subject: str, body: str) -> None:
    s = get_settings()
    if not s.smtp_host:
        # Development only: the log then shows the sign-up and reset links.
        log.warning("no SMTP host set; email to %s: %s\n%s", to, subject, body)
        return
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = s.mail_from, to, subject
    message.set_content(body)
    try:
        await aiosmtplib.send(
            message,
            hostname=s.smtp_host,
            port=s.smtp_port,
            username=s.smtp_username,
            password=s.smtp_password.get_secret_value() if s.smtp_password else None,
            start_tls=s.smtp_starttls,
        )
    except (aiosmtplib.SMTPException, OSError):
        log.exception("could not send email")
