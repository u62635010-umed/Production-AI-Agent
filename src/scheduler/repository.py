from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from src.database.models import SchedulerLog


class SQLSchedulerLogRepository:
    def __init__(self, session_factory: sessionmaker[Session]):
        self.session_factory = session_factory

    def has_succeeded(self, job_name: str, scheduled_time: datetime) -> bool:
        start = scheduled_time.replace(second=0, microsecond=0)
        end = start + timedelta(minutes=1)
        with self.session_factory() as session:
            result = session.scalar(
                select(SchedulerLog.job_id)
                .where(
                    SchedulerLog.job_name == job_name,
                    SchedulerLog.scheduled_time >= start,
                    SchedulerLog.scheduled_time < end,
                    SchedulerLog.execution_status == "Succeeded",
                )
                .limit(1)
            )
        return result is not None

    def start(self, job_name: str, scheduled_time: datetime) -> int:
        with self.session_factory() as session, session.begin():
            row = SchedulerLog(
                job_name=job_name,
                scheduled_time=scheduled_time,
                execution_status="Running",
            )
            session.add(row)
            session.flush()
            return int(row.job_id)

    def finish(
        self,
        job_id: int,
        execution_status: str,
        execution_time: float,
        error_message: str | None = None,
    ) -> None:
        with self.session_factory() as session, session.begin():
            row = session.get(SchedulerLog, job_id)
            if row is None:
                raise LookupError("Scheduler log row was not found.")
            row.execution_status = execution_status
            row.execution_time = max(0.0, execution_time)
            row.error_message = error_message[:1000] if error_message else None
