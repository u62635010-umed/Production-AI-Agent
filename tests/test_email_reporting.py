from __future__ import annotations

from datetime import date
from pathlib import Path

from src.config import Settings
from src.reporting.email import ReportEmailService, SMTPEmailSender, parse_recipients


class FakeHistory:
    def __init__(self, path: Path):
        self.path = path

    def get(self, report_id):
        if report_id != 7:
            return None
        return {
            "report_id": 7,
            "report_type": "monthly",
            "start_date": date(2026, 1, 1).isoformat(),
            "end_date": date(2026, 1, 31).isoformat(),
            "file_path": str(self.path),
        }


class FakeAnalytics:
    def summary(self, filters):
        assert filters.start_date == date(2026, 1, 1)
        return {
            "total_production_shots": 100,
            "total_ok_shots": 95,
            "total_rejected_shots": 5,
            "rejection_percentage": 5.0,
            "breakdown_minutes": 10,
            "target_achievement_percentage": 80.0,
        }


class FakeLogRepository:
    def __init__(self):
        self.claimed = set()
        self.finished = []

    def claim(self, scope, report_id, recipients, mode, max_attempts):
        keys = [f"{scope}:{mode}:{recipient.lower()}" for recipient in recipients]
        if any(key in self.claimed for key in keys):
            return False, keys
        self.claimed.update(keys)
        return True, keys

    def finish(self, keys, status, error_message=None, attempts_used=1):
        self.finished.append((keys, status, error_message, attempts_used))


class FakeSender:
    def __init__(self):
        self.calls = []

    def send(self, **kwargs):
        self.calls.append(kwargs)
        return "DryRun" if kwargs["dry_run"] else "Sent"


def test_recipient_parser_deduplicates_addresses():
    assert parse_recipients("ops@example.test; finance@example.test, OPS@example.test") == [
        "ops@example.test", "finance@example.test"
    ]


def test_report_email_dry_run_attaches_report_and_prevents_duplicate(tmp_path):
    output_dir = tmp_path / "reports"
    output_dir.mkdir()
    report_path = output_dir / "monthly.xlsx"
    report_path.write_bytes(b"synthetic-report")
    settings = Settings(
        base_dir=tmp_path,
        email_to="ops@example.test",
        email_cc="quality@example.test",
        email_enabled=False,
        email_dry_run=True,
    )
    sender = FakeSender()
    log_repository = FakeLogRepository()
    service = ReportEmailService(
        settings,
        FakeHistory(report_path),
        FakeAnalytics(),
        log_repository,
        sender=sender,
        output_dir=output_dir,
    )

    result = service.send_report(7)
    duplicate = service.send_report(7)

    assert result["email_status"] == "DryRun"
    assert result["dry_run"] is True
    assert result["recipient_count"] == 2
    assert sender.calls[0]["attachment_bytes"] == b"synthetic-report"
    assert sender.calls[0]["cc"] == ["quality@example.test"]
    assert "DRY RUN" in sender.calls[0]["html_body"]
    assert duplicate["already_processed"] is True
    assert len(sender.calls) == 1
    assert log_repository.finished[0][1] == "DryRun"


def test_dry_run_sender_never_opens_smtp(monkeypatch, tmp_path):
    settings = Settings(base_dir=tmp_path, email_enabled=True, email_dry_run=True)

    def unexpected_smtp(*_args, **_kwargs):
        raise AssertionError("Dry-run mode must not connect to SMTP.")

    monkeypatch.setattr("src.reporting.email.smtplib.SMTP", unexpected_smtp)
    monkeypatch.setattr("src.reporting.email.smtplib.SMTP_SSL", unexpected_smtp)
    result = SMTPEmailSender(settings).send(
        sender="sender@example.test",
        to=["ops@example.test"],
        cc=[],
        bcc=[],
        subject="Synthetic test",
        html_body="<p>dry-run</p>",
        attachment_name=None,
        attachment_bytes=None,
        dry_run=True,
    )

    assert result == "DryRun"


def test_test_email_uses_dry_run_when_enabled_flag_is_false(tmp_path):
    settings = Settings(base_dir=tmp_path, email_to="ops@example.test", email_enabled=False)
    sender = FakeSender()
    service = ReportEmailService(
        settings, FakeHistory(tmp_path / "missing.xlsx"), FakeAnalytics(), FakeLogRepository(), sender=sender
    )

    result = service.send_test_email()

    assert result["email_status"] == "DryRun"
    assert result["dry_run"] is True
    assert sender.calls[0]["attachment_bytes"] is None


def test_email_delivery_retries_are_bounded_and_record_success(monkeypatch, tmp_path):
    report_dir = tmp_path / "reports"
    report_dir.mkdir()
    report_path = report_dir / "monthly.xlsx"
    report_path.write_bytes(b"report")
    settings = Settings(
        base_dir=tmp_path,
        email_to="ops@example.test",
        email_enabled=True,
        email_dry_run=False,
        email_retry_attempts=3,
    )

    class FlakySender(FakeSender):
        def send(self, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) < 3:
                raise RuntimeError("synthetic SMTP failure")
            return "Sent"

    monkeypatch.setattr("src.reporting.email.time.sleep", lambda _seconds: None)
    sender = FlakySender()
    log_repository = FakeLogRepository()
    service = ReportEmailService(
        settings,
        FakeHistory(report_path),
        FakeAnalytics(),
        log_repository,
        sender=sender,
        output_dir=report_dir,
    )

    result = service.send_report(7, dry_run=False)

    assert result["email_status"] == "Sent"
    assert len(sender.calls) == 3
    assert log_repository.finished[0][1] == "Sent"
    assert log_repository.finished[0][3] == 3
