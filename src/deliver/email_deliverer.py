from __future__ import annotations

from email.message import EmailMessage

import aiosmtplib

from src.config.settings import SecretSettings
from src.core.models import DailyReport
from src.report.html_renderer import HtmlReportRenderer


class MissingEmailConfigError(RuntimeError):
    """Raised when email delivery is enabled without SMTP settings."""


class EmailDeliverer:
    name = "email"

    def __init__(
        self,
        secrets: SecretSettings,
        *,
        renderer: HtmlReportRenderer | None = None,
    ) -> None:
        self.secrets = secrets
        self.renderer = renderer or HtmlReportRenderer()

    async def deliver(self, report: DailyReport) -> None:
        host = self.secrets.reveal("smtp_host")
        sender = self.secrets.reveal("smtp_from") or self.secrets.reveal("smtp_user")
        recipient = self.secrets.reveal("smtp_to")
        if not host or not sender or not recipient:
            raise MissingEmailConfigError(
                "SMTP_HOST, SMTP_FROM/SMTP_USER, and SMTP_TO are required"
            )

        message = EmailMessage()
        message["From"] = sender
        message["To"] = recipient
        message["Subject"] = report.title
        message.set_content("Your TG-Digest report is attached as HTML.")
        message.add_alternative(self.renderer.render(report), subtype="html")
        await aiosmtplib.send(
            message,
            hostname=host,
            port=self.secrets.smtp_port or 587,
            username=self.secrets.reveal("smtp_user"),
            password=self.secrets.reveal("smtp_pass"),
            start_tls=True,
        )
