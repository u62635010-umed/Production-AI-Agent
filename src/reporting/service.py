from __future__ import annotations

from pathlib import Path

from src.database.analytics import AnalyticsFilters, SQLAnalyticsService
from src.reporting.excel import generate_excel_report
from src.reporting.periods import ReportingPeriod


class ProductionReportGenerator:
    def __init__(self, analytics: SQLAnalyticsService, history_repository, output_dir: Path):
        self.analytics = analytics
        self.history_repository = history_repository
        self.output_dir = Path(output_dir)

    @staticmethod
    def _collect_trend(analytics: SQLAnalyticsService, period: str, filters: AnalyticsFilters) -> dict:
        first_page = analytics.trend(period, filters, limit=500, offset=0)
        items = list(first_page["items"])
        offset = len(items)
        while offset < first_page["total"]:
            page = analytics.trend(period, filters, limit=500, offset=offset)
            if not page["items"]:
                break
            items.extend(page["items"])
            offset += len(page["items"])
        return {**first_page, "items": items, "limit": len(items)}

    def _collect_group(self, dimension: str, filters: AnalyticsFilters) -> dict:
        first_page = self.analytics.grouped(dimension, filters, limit=500, offset=0)
        items = list(first_page["items"])
        offset = len(items)
        while offset < first_page["total"]:
            page = self.analytics.grouped(dimension, filters, limit=500, offset=offset)
            if not page["items"]:
                break
            items.extend(page["items"])
            offset += len(page["items"])
        return {**first_page, "items": items, "limit": len(items)}

    def generate(self, period: ReportingPeriod) -> dict:
        current_filters = AnalyticsFilters(start_date=period.start_date, end_date=period.end_date)
        previous_filters = AnalyticsFilters(
            start_date=period.previous_start_date,
            end_date=period.previous_end_date,
        )
        data = {
            "summary": self.analytics.summary(current_filters),
            "previous_summary": self.analytics.summary(previous_filters),
            "machine": self._collect_group("machine", current_filters),
            "shift": self._collect_group("shift", current_filters),
            "component": self._collect_group("component", current_filters),
            "rejection": self.analytics.rejection(current_filters, limit=500, offset=0),
            "breakdown": self.analytics.breakdown(current_filters, limit=500, offset=0),
            "daily": self._collect_trend(self.analytics, "daily", current_filters),
            "monthly": self._collect_trend(self.analytics, "monthly", current_filters),
            "quarterly": self._collect_trend(self.analytics, "quarterly", current_filters),
            "hourly": self._collect_trend(self.analytics, "hourly", current_filters),
            "details": self.analytics.detailed_rows(current_filters),
        }
        path = generate_excel_report(period, self.output_dir, data)
        try:
            report_id = self.history_repository.create(
                period.report_type,
                period.start_date,
                period.end_date,
                path,
            )
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return {
            "report_id": report_id,
            "report_type": period.report_type,
            "label": period.label,
            "start_date": period.start_date.isoformat(),
            "end_date": period.end_date.isoformat(),
            "file_name": path.name,
            "report_status": "Generated",
        }
