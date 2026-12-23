from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from email.message import EmailMessage
from email.utils import parseaddr
import hashlib
import html
from pathlib import Path
import smtplib
import ssl
import time
from typing import Protocol
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from src.config import Settings
from src.database.analytics import AnalyticsFilters, SQLAnalyticsService
from src.database.models import EmailLog
from src.reporting.repository import SQLReportHistoryRepository


def parse_recipients(value: str | list[str] | None) -> list[str]:
    values = value if isinstance(value, list) else (value or "").replace(";", ",").split(",")
    results = []
    seen = set()
    for raw in values:
        _, address = parseaddr(str(raw).strip())
        address = address.strip()
        normalized = address.casefold()
        if address and "@" in address and normalized not in seen:
            results.append(address)
            seen.add(normalized)
    return results


class EmailSender(Protocol):
    def send(
        self,
        *,
        sender: str,
        to: list[str],
        cc: list[str],
        bcc: list[str],
        subject: str,
        html_body: str,
        attachment_name: str | None,
        attachment_bytes: bytes | None,
        dry_run: bool,
    ) -> str: ...


class SMTPEmailSender:
    def __init__(self, settings: Settings):
        self.settings = settings

    def send(
        self,
        *,
        sender: str,
        to: list[str],
        cc: list[str],
        bcc: list[str],
        subject: str,
        html_body: str,
        attachment_name: str | None,
        attachment_bytes: bytes | None,
        dry_run: bool,
    ) -> str:
        if dry_run:
            return "DryRun"
        if not self.settings.email_enabled:
            raise RuntimeError("Live email sending is disabled by EMAIL_ENABLED.")
        if not self.settings.smtp_host or not sender:
            raise ValueError("SMTP_HOST and EMAIL_FROM are required for live email delivery.")
        message = EmailMessage()
        message["From"] = sender
        message["To"] = ", ".join(to)
        if cc:
            message["Cc"] = ", ".join(cc)
        message["Subject"] = subject
        message.set_content("This production report email contains an HTML summary.")
        message.add_alternative(html_body, subtype="html")
        if attachment_name and attachment_bytes is not None:
            message.add_attachment(
                attachment_bytes,
                maintype="application",
                subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                filename=attachment_name,
            )
        all_recipients = list(dict.fromkeys(to + cc + bcc))
        context = ssl.create_default_context()
        if self.settings.smtp_port == 465:
            with smtplib.SMTP_SSL(
                self.settings.smtp_host,
                self.settings.smtp_port,
                timeout=self.settings.smtp_timeout_seconds,
                context=context,
            ) as smtp:
                self._login(smtp)
                smtp.send_message(message, from_addr=sender, to_addrs=all_recipients)
        else:
            with smtplib.SMTP(
                self.settings.smtp_host,
                self.settings.smtp_port,
                timeout=self.settings.smtp_timeout_seconds,
            ) as smtp:
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
                self._login(smtp)
                smtp.send_message(message, from_addr=sender, to_addrs=all_recipients)
        return "Sent"

    def _login(self, smtp) -> None:
        if self.settings.smtp_username:
            smtp.login(self.settings.smtp_username, self.settings.smtp_password)


class SQLEmailLogRepository:
    """Claim each report/recipient/mode once, then persist the outcome."""

    def __init__(self, session_factory: sessionmaker[Session]):
        self.session_factory = session_factory

    @staticmethod
    def _key(scope: str, mode: str, recipient: str) -> str:
        token = hashlib.sha256(recipient.lower().encode("utf-8")).hexdigest()
        return f"{scope}:{mode}:{token}"

    def claim(self, scope: str, report_id: int | None, recipients: list[str], mode: str, max_attempts: int) -> tuple[bool, list[str]]:
        keys = [self._key(scope, mode, recipient) for recipient in recipients]
        now = datetime.now(UTC)
        with self.session_factory() as session, session.begin():
            rows: list[EmailLog | None] = []
            for key in keys:
                statement = (
                    select(EmailLog)
                    .where(EmailLog.delivery_key == key)
                    .with_hint(EmailLog, "WITH (UPDLOCK, HOLDLOCK)", dialect_name="mssql")
                )
                rows.append(session.scalar(statement))
            for row in rows:
                if row is None:
                    continue
                completed = row.email_status == ("DryRun" if mode == "dryrun" else "Sent")
                if completed:
                    return False, keys
                if row.email_status == "Skipped" and row.sent_at and now - row.sent_at < timedelta(minutes=5):
                    return False, keys
                if row.email_status in {"Failed", "Skipped"} and row.retry_count >= max_attempts:
                    return False, keys
            for key, recipient, row in zip(keys, recipients, rows):
                if row is None:
                    session.add(
                        EmailLog(
                            report_id=report_id,
                            delivery_key=key,
                            recipient=recipient[:320],
                            email_status="Skipped",
                            retry_count=1,
                            error_message="Delivery reserved; completion is pending.",
                            sent_at=now,
                        )
                    )
                else:
                    row.email_status = "Skipped"
                    row.retry_count += 1
                    row.error_message = "Delivery reserved; completion is pending."
                    row.sent_at = now
            session.flush()
        return True, keys

    def finish(
        self,
        keys: list[str],
        status: str,
        error_message: str | None = None,
        attempts_used: int = 1,
    ) -> None:
        now = datetime.now(UTC)
        with self.session_factory() as session, session.begin():
            rows = session.scalars(select(EmailLog).where(EmailLog.delivery_key.in_(keys))).all()
            for row in rows:
                row.email_status = status
                row.sent_at = now if status in {"Sent", "DryRun"} else None
                row.error_message = (error_message[:1000] if error_message else None)
                if status == "Failed":
                    row.retry_count = min(100, row.retry_count + max(0, attempts_used - 1))


class ReportEmailService:
    def __init__(
        self,
        settings: Settings,
        history_repository: SQLReportHistoryRepository,
        analytics: SQLAnalyticsService,
        email_log_repository: SQLEmailLogRepository,
        sender: EmailSender | None = None,
        output_dir: Path | None = None,
    ):
        self.settings = settings
        self.history_repository = history_repository
        self.analytics = analytics
        self.email_log_repository = email_log_repository
        self.sender = sender or SMTPEmailSender(settings)
        self.output_dir = Path(output_dir or settings.output_dir / "reports").resolve()

    def send_test_email(self, recipients: list[str] | None = None, dry_run: bool = True) -> dict:
        to = parse_recipients(recipients or self.settings.email_to)
        cc = parse_recipients(self.settings.email_cc)
        bcc = parse_recipients(self.settings.email_bcc)
        if not to:
            raise ValueError("Configure at least one recipient in EMAIL_TO or the request.")
        forced_dry_run = bool(dry_run or self.settings.email_dry_run or not self.settings.email_enabled)
        all_recipients = list(dict.fromkeys(to + cc + bcc))
        mode = "dryrun" if forced_dry_run else "live"
        claimed, keys = self.email_log_repository.claim(
            f"test:{uuid4().hex}", None, all_recipients, mode, max(1, self.settings.email_retry_attempts)
        )
        if not claimed:
            return {"email_status": "Skipped", "already_processed": True, "dry_run": forced_dry_run}
        status = self._send_with_retries(
            keys,
            sender=self.settings.email_from,
            to=to,
            cc=cc,
            bcc=bcc,
            subject="HPDC Production AI Agent email test",
            html_body=(
                "<html><body><h2>Email configuration test</h2>"
                "<p>SMTP configuration is ready.</p></body></html>"
            ),
            attachment_name=None,
            attachment_bytes=None,
            dry_run=forced_dry_run,
        )
        return {"email_status": status, "dry_run": forced_dry_run, "recipient_count": len(all_recipients)}

    def send_report(
        self,
        report_id: int,
        recipients: list[str] | None = None,
        dry_run: bool = True,
    ) -> dict:
        report = self.history_repository.get(report_id)
        if report is None:
            raise LookupError("The report was not found.")
        path = Path(report["file_path"]).resolve()
        if not path.is_relative_to(self.output_dir) or not path.is_file():
            raise FileNotFoundError("The generated report file is missing or outside the configured report folder.")
        to = parse_recipients(recipients or self.settings.email_to)
        cc = parse_recipients(self.settings.email_cc)
        bcc = parse_recipients(self.settings.email_bcc)
        if not to:
            raise ValueError("Configure at least one recipient in EMAIL_TO or the request.")
        forced_dry_run = bool(dry_run or self.settings.email_dry_run or not self.settings.email_enabled)
        period_filter = AnalyticsFilters(
            start_date=date.fromisoformat(report["start_date"]),
            end_date=date.fromisoformat(report["end_date"]),
        )
        summary = self.analytics.summary(period_filter)
        body = self._html_summary(report, summary, forced_dry_run)
        attachment = path.read_bytes()
        recipients_all = list(dict.fromkeys(to + cc + bcc))
        mode = "dryrun" if forced_dry_run else "live"
        scope = f"report:{report_id}"
        claimed, keys = self.email_log_repository.claim(
            scope, report_id, recipients_all, mode, max(1, self.settings.email_retry_attempts)
        )
        if not claimed:
            return {"report_id": report_id, "email_status": "Skipped", "already_processed": True, "dry_run": forced_dry_run}

        status = self._send_with_retries(
            keys,
            sender=self.settings.email_from,
            to=to,
            cc=cc,
            bcc=bcc,
            subject=f"HPDC Production Report - {report['report_type'].title()} {report['start_date']} to {report['end_date']}",
            html_body=body,
            attachment_name=path.name,
            attachment_bytes=attachment,
            dry_run=forced_dry_run,
        )
        return {
            "report_id": report_id,
            "email_status": status,
            "dry_run": forced_dry_run,
            "recipient_count": len(recipients_all),
            "file_name": path.name,
        }

    def _send_with_retries(self, keys: list[str], **message) -> str:
        max_attempts = max(1, self.settings.email_retry_attempts)
        last_error = None
        for attempt in range(max_attempts):
            try:
                status = self.sender.send(**message)
                self.email_log_repository.finish(keys, status, attempts_used=attempt + 1)
                return status
            except Exception as exc:
                last_error = exc
                if attempt + 1 < max_attempts:
                    time.sleep(min(2 ** attempt, 4))
        self.email_log_repository.finish(
            keys,
            "Failed",
            type(last_error).__name__ if last_error else "Email delivery failed",
            attempts_used=max_attempts,
        )
        if last_error is not None:
            raise last_error
        raise RuntimeError("Email delivery failed.")

    @staticmethod
    def _html_summary(report: dict, summary: dict, dry_run: bool) -> str:
        rows = [
            ("Reporting period", f"{report['start_date']} to {report['end_date']}"),
            ("Total production shots", summary.get("total_production_shots")),
            ("Total OK shots", summary.get("total_ok_shots")),
            ("Total rejected shots", summary.get("total_rejected_shots")),
            ("Rejection percentage", summary.get("rejection_percentage")),
            ("Breakdown minutes", summary.get("breakdown_minutes")),
            ("Target achievement", summary.get("target_achievement_percentage")),
        ]
        table = "".join(
            f"<tr><th style='text-align:left;padding:6px'>{html.escape(label)}</th>"
            f"<td style='padding:6px'>{html.escape(str(value if value is not None else 'N/A'))}</td></tr>"
            for label, value in rows
        )
        mode_banner = "<p><strong>DRY RUN - no email was sent.</strong></p>" if dry_run else ""
        return (
            "<html><body><h2>HPDC Production Report</h2>"
            f"{mode_banner}<table>{table}</table>"
            "<p>The report workbook is attached.</p></body></html>"
        )
