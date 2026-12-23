from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from src.config import Settings
from src.scheduler.jobs import AutomatedReportJobs
from src.scheduler.run import _catch_up_recent_missed_jobs


class FakeSchedulerLogs:
    def __init__(self):
        self.succeeded = set()
        self.started = []
        self.finished = []

    def has_succeeded(self, job_name, scheduled_time):
        return (job_name, scheduled_time.replace(second=0, microsecond=0)) in self.succeeded

    def start(self, job_name, scheduled_time):
        self.started.append((job_name, scheduled_time))
        return len(self.started)

    def finish(self, job_id, execution_status, execution_time, error_message=None):
        self.finished.append((job_id, execution_status, execution_time, error_message))
        if execution_status == "Succeeded":
            job_name, scheduled_time = self.started[job_id - 1]
            self.succeeded.add((job_name, scheduled_time.replace(second=0, microsecond=0)))


class FakeHistory:
    def __init__(self):
        self.find_calls = []

    def find_period(self, report_type, start_date, end_date):
        self.find_calls.append((report_type, start_date, end_date))
        return None


class FakeGenerator:
    def __init__(self):
        self.periods = []

    def generate(self, period):
        self.periods.append(period)
        return {"report_id": 44, "report_type": period.report_type}


class FakeEmail:
    def __init__(self):
        self.report_ids = []

    def send_report(self, report_id, dry_run=True):
        self.report_ids.append((report_id, dry_run))
        return {"email_status": "DryRun", "dry_run": dry_run}


def make_jobs(tmp_path, email_to=""):
    settings = Settings(base_dir=tmp_path, email_to=email_to, email_enabled=False, email_dry_run=True)
    history = FakeHistory()
    generator = FakeGenerator()
    email = FakeEmail()
    logs = FakeSchedulerLogs()
    jobs = AutomatedReportJobs(settings, generator, history, email, logs)
    return jobs, history, generator, email, logs


def test_monthly_job_generates_previous_complete_month_and_skips_duplicate(tmp_path):
    jobs, history, generator, email, logs = make_jobs(tmp_path)
    scheduled = datetime(2026, 6, 1, 9, 0, tzinfo=ZoneInfo("Asia/Kolkata"))

    first = jobs.monthly(scheduled)
    duplicate = jobs.monthly(scheduled)

    assert first["status"] == "Succeeded"
    assert history.find_calls[0][0] == "monthly"
    assert history.find_calls[0][1].isoformat() == "2026-05-01"
    assert history.find_calls[0][2].isoformat() == "2026-05-31"
    assert len(generator.periods) == 1
    assert duplicate["status"] == "Skipped"
    assert logs.finished[0][1] == "Succeeded"
    assert email.report_ids == []


def test_scheduled_email_uses_dry_run_when_live_delivery_is_disabled(tmp_path):
    jobs, _history, _generator, email, _logs = make_jobs(tmp_path, email_to="ops@example.test")
    scheduled = datetime(2026, 6, 1, 9, 0, tzinfo=ZoneInfo("Asia/Kolkata"))

    result = jobs.monthly(scheduled)

    assert result["email"]["email_status"] == "DryRun"
    assert email.report_ids == [(44, True)]


def test_scheduler_catches_up_recent_monthly_and_quarterly_jobs_only():
    class RecordingJobs:
        def __init__(self):
            self.calls = []

        def monthly(self, scheduled_time):
            self.calls.append(("monthly", scheduled_time))

        def quarterly(self, scheduled_time):
            self.calls.append(("quarterly", scheduled_time))

    timezone = ZoneInfo("Asia/Kolkata")
    jobs = RecordingJobs()

    _catch_up_recent_missed_jobs(jobs, datetime(2026, 1, 3, 10, 0, tzinfo=timezone), timezone)
    assert [name for name, _ in jobs.calls] == ["monthly", "quarterly"]
    assert all(when == datetime(2026, 1, 1, 9, 0, tzinfo=timezone) for _, when in jobs.calls)

    jobs.calls.clear()
    _catch_up_recent_missed_jobs(jobs, datetime(2026, 1, 9, 10, 0, tzinfo=timezone), timezone)
    assert jobs.calls == []
