from __future__ import annotations

from datetime import datetime
from pathlib import Path
import logging
from threading import Lock
import time

from src.config import Settings
from src.reporting.email import ReportEmailService, parse_recipients
from src.reporting.periods import previous_complete_month, previous_complete_quarter
from src.reporting.repository import SQLReportHistoryRepository
from src.reporting.service import ProductionReportGenerator
from src.scheduler.repository import SQLSchedulerLogRepository


logger = logging.getLogger("production_ai_agent.scheduler")


class AutomatedReportJobs:
    def __init__(
        self,
        settings: Settings,
        report_generator: ProductionReportGenerator,
        history_repository: SQLReportHistoryRepository,
        email_service: ReportEmailService,
        log_repository: SQLSchedulerLogRepository,
    ):
        self.settings = settings
        self.report_generator = report_generator
        self.history_repository = history_repository
        self.email_service = email_service
        self.log_repository = log_repository
        self._execution_lock = Lock()

    def monthly(self, scheduled_time: datetime) -> dict:
        return self._run("monthly_report", scheduled_time, previous_complete_month(scheduled_time.date()))

    def quarterly(self, scheduled_time: datetime) -> dict:
        return self._run("quarterly_report", scheduled_time, previous_complete_quarter(scheduled_time.date()))

    def _run(self, job_name: str, scheduled_time: datetime, period) -> dict:
        with self._execution_lock:
            return self._run_locked(job_name, scheduled_time, period)

    def _run_locked(self, job_name: str, scheduled_time: datetime, period) -> dict:
        scheduled_time = scheduled_time.replace(second=0, microsecond=0)
        if self.log_repository.has_succeeded(job_name, scheduled_time):
            return {"status": "Skipped", "reason": "This scheduled run already succeeded."}
        log_id = self.log_repository.start(job_name, scheduled_time)
        started = time.perf_counter()
        try:
            existing = self.history_repository.find_period(
                period.report_type, period.start_date, period.end_date
            )
            if existing and Path(existing["file_path"]).is_file():
                generated = existing
            else:
                generated = self.report_generator.generate(period)

            recipients_configured = bool(
                parse_recipients(self.settings.email_to)
                or parse_recipients(self.settings.email_cc)
                or parse_recipients(self.settings.email_bcc)
            )
            if recipients_configured:
                email_result = self.email_service.send_report(
                    generated["report_id"],
                    dry_run=self.settings.email_dry_run or not self.settings.email_enabled,
                )
            else:
                email_result = {"email_status": "Skipped", "reason": "No email recipients are configured."}

            self.log_repository.finish(log_id, "Succeeded", time.perf_counter() - started)
            return {"status": "Succeeded", "report": generated, "email": email_result}
        except Exception as exc:
            logger.error("Scheduled report job failed job=%s error_type=%s", job_name, type(exc).__name__)
            self.log_repository.finish(
                log_id,
                "Failed",
                time.perf_counter() - started,
                error_message=type(exc).__name__,
            )
            return {"status": "Failed", "error_type": type(exc).__name__}
