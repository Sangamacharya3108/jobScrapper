"""Alerting via Email, Telegram, and Discord."""

import httpx
import aiosmtplib
from email.mime.text import MIMEText

from src.core.config import get_settings
from src.core.logging import get_logger
from src.models import Job

logger = get_logger(__name__)
settings = get_settings()


class AlertService:
    async def notify_high_match_job(self, job: Job, score: float, company_name: str = "Unknown") -> None:
        if score < settings.match_alert_threshold:
            return

        title = f"🎯 High Match Job ({score:.0f}/100): {job.title}"
        body = self._format_job_message(job, score, company_name)

        if self._should_alert(job, score):
            await self._send_all(title, body)

    async def notify_new_internship(self, job: Job, company_name: str = "Unknown") -> None:
        if not job.is_internship:
            return
        title = f"🎓 New Internship: {job.title}"
        body = self._format_job_message(job, job.match_score or 0, company_name)
        await self._send_all(title, body)

    def _should_alert(self, job: Job, score: float) -> bool:
        if score >= settings.match_alert_threshold:
            return True
        if job.is_internship:
            return True
        if job.visa_sponsorship:
            return True
        if job.is_remote:
            return True
        return False

    def _format_job_message(self, job: Job, score: float, company_name: str = "Unknown") -> str:
        lines = [
            f"**{job.title}** at {company_name}",
            f"Score: {score:.1f}/100",
            f"Location: {job.location or 'N/A'}",
            f"Remote: {'Yes' if job.is_remote else 'No'}",
            f"Internship: {'Yes' if job.is_internship else 'No'}",
            f"Visa Sponsorship: {'Yes' if job.visa_sponsorship else 'Unknown'}",
            f"Apply: {job.application_url}",
            f"Source: {job.source}",
        ]
        return "\n".join(lines)

    async def _send_all(self, title: str, body: str) -> None:
        tasks = []
        if settings.alert_email_enabled:
            tasks.append(self._send_email(title, body))
        if settings.telegram_enabled:
            tasks.append(self._send_telegram(f"{title}\n\n{body}"))
        if settings.discord_enabled:
            tasks.append(self._send_discord(title, body))

        for task in tasks:
            try:
                await task
            except Exception as e:
                logger.error("alert_send_failed", error=str(e))

    async def _send_email(self, subject: str, body: str) -> None:
        msg = MIMEText(body)
        msg["Subject"] = subject
        msg["From"] = settings.smtp_user
        msg["To"] = settings.alert_to_email

        await aiosmtplib.send(
            msg,
            hostname=settings.smtp_host,
            port=settings.smtp_port,
            username=settings.smtp_user,
            password=settings.smtp_password,
            start_tls=True,
        )

    async def _send_telegram(self, message: str) -> None:
        url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
        async with httpx.AsyncClient() as client:
            await client.post(url, json={
                "chat_id": settings.telegram_chat_id,
                "text": message,
                "parse_mode": "Markdown",
            })

    async def _send_discord(self, title: str, body: str) -> None:
        async with httpx.AsyncClient() as client:
            await client.post(settings.discord_webhook_url, json={
                "embeds": [{"title": title, "description": body, "color": 5814783}],
            })
