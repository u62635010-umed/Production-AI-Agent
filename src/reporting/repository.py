from __future__ import annotations

from datetime import date
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from src.database.models import ReportHistory


class SQLReportHistoryRepository:
    def __init__(self, session_factory: sessionmaker[Session]):
        self.session_factory = session_factory

    def create(self, report_type: str, start_date: date, end_date: date, file_path: Path) -> int:
        with self.session_factory() as session, session.begin():
            row = ReportHistory(
                report_type=report_type,
                start_date=start_date,
                end_date=end_date,
                file_path=str(file_path.resolve()),
                report_status="Generated",
            )
            session.add(row)
            session.flush()
            return int(row.report_id)

    def list(self, limit: int = 100, offset: int = 0) -> dict:
        with self.session_factory() as session:
            total = int(session.scalar(select(func.count(ReportHistory.report_id))) or 0)
            rows = session.scalars(
                select(ReportHistory)
                .order_by(ReportHistory.generated_at.desc(), ReportHistory.report_id.desc())
                .offset(offset)
                .limit(limit)
            ).all()
        return {
            "items": [self._serialize(row) for row in rows],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    def get(self, report_id: int) -> dict | None:
        with self.session_factory() as session:
            row = session.get(ReportHistory, report_id)
            return self._serialize(row, include_path=True) if row is not None else None

    def find_period(self, report_type: str, start_date: date, end_date: date) -> dict | None:
        with self.session_factory() as session:
            row = session.scalar(
                select(ReportHistory)
                .where(
                    ReportHistory.report_type == report_type,
                    ReportHistory.start_date == start_date,
                    ReportHistory.end_date == end_date,
                    ReportHistory.report_status == "Generated",
                )
                .order_by(ReportHistory.report_id.desc())
                .limit(1)
            )
            return self._serialize(row, include_path=True) if row is not None else None

    @staticmethod
    def _serialize(row: ReportHistory, include_path: bool = False) -> dict:
        result = {
            "report_id": int(row.report_id),
            "report_type": row.report_type,
            "start_date": row.start_date.isoformat(),
            "end_date": row.end_date.isoformat(),
            "file_name": Path(row.file_path).name,
            "generated_at": row.generated_at.isoformat() if row.generated_at else None,
            "report_status": row.report_status,
        }
        if include_path:
            result["file_path"] = row.file_path
        return result
