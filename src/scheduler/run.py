from __future__ import annotations

from datetime import datetime, timedelta
import logging
from threading import Event
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from src.config import Settings
from src.database.analytics import SQLAnalyticsService
from src.database.connection import create_session_factory, create_sql_server_engine
from src.reporting.email import ReportEmailService, SQLEmailLogRepository
from src.reporting.repository import SQLReportHistoryRepository
from src.reporting.service import ProductionReportGenerator
from src.scheduler.jobs import AutomatedReportJobs
from src.scheduler.repository import SQLSchedulerLogRepository


logger = logging.getLogger("production_ai_agent.scheduler")
LOCK_RESOURCE = "HPDC-Production-AI-Report-Scheduler"


def _acquire_database_lock(engine):
    connection = engine.connect()
    try:
        result = connection.exec_driver_sql(
            "SET NOCOUNT ON; "
            "DECLARE @lock_result int; "
            "EXEC @lock_result = sys.sp_getapplock "
            f"@Resource=N'{LOCK_RESOURCE}', @LockMode=N'Exclusive', "
            "@LockOwner=N'Session', @LockTimeout=0; "
            "SELECT @lock_result;"
        ).scalar_one()
        if int(result) < 0:
            connection.close()
            return None
        return connection
    except Exception:
        connection.close()
        raise


def _release_database_lock(connection) -> None:
    try:
        connection.exec_driver_sql(
            f"EXEC sys.sp_releaseapplock @Resource=N'{LOCK_RESOURCE}', @LockOwner=N'Session';"
        )
    finally:
        connection.close()


def _catch_up_recent_missed_jobs(jobs: AutomatedReportJobs, now: datetime, timezone: ZoneInfo) -> None:
    monthly_time = datetime(now.year, now.month, 1, 9, 0, tzinfo=timezone)
    if monthly_time <= now <= monthly_time + timedelta(days=7):
        jobs.monthly(monthly_time)

    if now.month in {1, 4, 7, 10}:
        quarterly_time = datetime(now.year, now.month, 1, 9, 0, tzinfo=timezone)
        if quarterly_time <= now <= quarterly_time + timedelta(days=7):
            jobs.quarterly(quarterly_time)


def run_scheduler(settings: Settings | None = None) -> int:
    settings = settings or Settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if not settings.scheduler_enabled:
        logger.info("Scheduler is disabled. Set SCHEDULER_ENABLED=true in the private .env to start it.")
        return 0
    if not settings.sql_enabled:
        logger.error("Scheduler requires SQL_ENABLED=true.")
        return 2
    try:
        timezone = ZoneInfo(settings.timezone_name)
    except ZoneInfoNotFoundError:
        logger.error("Invalid scheduler timezone configuration.")
        return 2

    engine = create_sql_server_engine(settings)
    lock_connection = None
    scheduler = None
    try:
        lock_connection = _acquire_database_lock(engine)
        if lock_connection is None:
            logger.info("Another report scheduler already owns the SQL application lock.")
            return 0
        session_factory = create_session_factory(engine)
        analytics = SQLAnalyticsService(session_factory)
        history = SQLReportHistoryRepository(session_factory)
        generator = ProductionReportGenerator(analytics, history, settings.output_dir / "reports")
        email_service = ReportEmailService(
            settings,
            history,
            analytics,
            SQLEmailLogRepository(session_factory),
            output_dir=settings.output_dir / "reports",
        )
        scheduler_logs = SQLSchedulerLogRepository(session_factory)
        jobs = AutomatedReportJobs(settings, generator, history, email_service, scheduler_logs)
        scheduler = BackgroundScheduler(
            timezone=timezone,
            job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 86400},
        )
        scheduler.add_job(
            lambda: jobs.monthly(datetime.now(timezone)),
            CronTrigger(day=1, hour=9, minute=0, timezone=timezone),
            id="monthly-production-report",
            replace_existing=True,
        )
        scheduler.add_job(
            lambda: jobs.quarterly(datetime.now(timezone)),
            CronTrigger(month="1,4,7,10", day=1, hour=9, minute=0, timezone=timezone),
            id="quarterly-production-report",
            replace_existing=True,
        )
        scheduler.start()
        _catch_up_recent_missed_jobs(jobs, datetime.now(timezone), timezone)
        logger.info("Monthly and quarterly report jobs started with timezone %s.", settings.timezone_name)
        Event().wait()
        return 0
    except KeyboardInterrupt:
        logger.info("Scheduler shutdown requested.")
        return 0
    finally:
        if scheduler is not None and scheduler.running:
            scheduler.shutdown(wait=True)
        if lock_connection is not None:
            _release_database_lock(lock_connection)
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(run_scheduler())
