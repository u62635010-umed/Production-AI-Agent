from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient

from src.backend.main import create_app
from src.config import Settings
from src.database.analytics import AnalyticsFilters, SQLAnalyticsService


class FakeResult:
    def __init__(self, rows):
        self.rows = rows

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def one(self):
        return self.rows[0]


class FakeSession:
    def __init__(self, responses, calls):
        self.responses = responses
        self.calls = calls

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, params):
        query = str(statement)
        self.calls.append((query, params))
        for marker, response in self.responses.items():
            if marker in query:
                return FakeResult(response)
        raise AssertionError(f"Unexpected SQL query: {query}")


class FakeSessionFactory:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def __call__(self):
        return FakeSession(self.responses, self.calls)


def test_summary_calculates_kpis_and_preserves_bound_filters():
    factory = FakeSessionFactory(
        {
            "FROM dbo.vw_ApprovedHourlyProduction": [
                {
                    "total_production_shots": 100,
                    "total_ok_shots": 93,
                    "total_rejected_shots": 7,
                    "breakdown_minutes": 12,
                    "theoretical_pieces": 200,
                    "production_rows": 4,
                    "rows_with_total_shots": 4,
                    "rows_with_cavity_count": 4,
                    "rows_with_ok_shots": 3,
                    "rows_with_rejected_shots": 4,
                }
            ],
            "FROM dbo.vw_ApprovedShiftTarget": [
                {"production_target_shots": 120, "target_rows": 2}
            ],
            "FROM dbo.vw_ShiftPerformance": [
                {
                    "shift_count": 2,
                    "reliable_shift_count": 2,
                    "planned_minutes": 960,
                    "reliable_breakdown_minutes": 12,
                }
            ],
        }
    )
    service = SQLAnalyticsService(factory)
    filters = AnalyticsFilters(
        start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 31),
        machine_id="M-1' OR 1=1 --",
    )

    result = service.summary(filters)

    assert result["rejection_percentage"] == 7.0
    assert result["quality_percentage"] == 93.0
    assert result["target_achievement_percentage"] == 83.33
    assert result["breakdown_minutes"] == 12
    assert result["machine_availability_percentage"] == 98.75
    assert result["theoretical_production_pieces"] == 200
    assert result["data_completeness"]["rows_with_ok_shots"] == 3
    assert len(factory.calls) == 3
    query, params = factory.calls[0]
    assert ":machine_id" in query
    assert "M-1' OR 1=1 --" not in query
    assert params["machine_id"] == "M-1' OR 1=1 --"
    assert params["start_date"] == date(2026, 1, 1)


def test_empty_data_returns_null_percentages():
    factory = FakeSessionFactory(
        {
            "FROM dbo.vw_ApprovedHourlyProduction": [
                {
                    "total_production_shots": None,
                    "total_ok_shots": None,
                    "total_rejected_shots": None,
                    "breakdown_minutes": None,
                    "theoretical_pieces": None,
                    "production_rows": 0,
                    "rows_with_total_shots": 0,
                    "rows_with_cavity_count": 0,
                    "rows_with_ok_shots": 0,
                    "rows_with_rejected_shots": 0,
                }
            ],
            "FROM dbo.vw_ApprovedShiftTarget": [
                {"production_target_shots": None, "target_rows": 0}
            ],
            "FROM dbo.vw_ShiftPerformance": [
                {
                    "shift_count": 0,
                    "reliable_shift_count": 0,
                    "planned_minutes": None,
                    "reliable_breakdown_minutes": None,
                }
            ],
        }
    )

    result = SQLAnalyticsService(factory).summary(AnalyticsFilters())

    assert result["total_production_shots"] is None
    assert result["rejection_percentage"] is None
    assert result["quality_percentage"] is None
    assert result["target_achievement_percentage"] is None
    assert result["machine_availability_percentage"] is None
    assert result["theoretical_production_pieces"] is None


def test_grouped_query_uses_allowlisted_dimension_and_database_paging():
    factory = FakeSessionFactory(
        {
            "WITH Actual AS": [
                {
                    "key": 2,
                    "total_production_shots": 50,
                    "total_ok_shots": 45,
                    "total_rejected_shots": 5,
                    "breakdown_minutes": 4,
                    "production_rows": 2,
                    "production_target_shots": 60,
                    "total_groups": 8,
                }
            ]
        }
    )

    result = SQLAnalyticsService(factory).grouped("shift", AnalyticsFilters(), limit=1, offset=3)

    query, params = factory.calls[0]
    assert "GROUP BY ShiftNumber" in query
    assert "OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY" in query
    assert params["offset"] == 3
    assert params["limit"] == 1
    assert result["items"][0]["key"] == 2
    assert result["items"][0]["target_achievement_percentage"] == 83.33
    assert result["total"] == 8


def test_pareto_returns_percent_and_cumulative_percent():
    factory = FakeSessionFactory(
        {
            "WITH Grouped AS": [
                {
                    "Code": "R01",
                    "Description": "Cold shut",
                    "Measure": 6,
                    "total": 2,
                    "percentage": 60.0,
                    "cumulative_percentage": 60.0,
                },
                {
                    "Code": "R02",
                    "Description": "Porosity",
                    "Measure": 4,
                    "total": 2,
                    "percentage": 40.0,
                    "cumulative_percentage": 100.0,
                },
            ]
        }
    )

    result = SQLAnalyticsService(factory).rejection(AnalyticsFilters(), limit=2)

    assert result["items"][0]["code"] == "R01"
    assert result["items"][1]["cumulative_percentage"] == 100
    query, params = factory.calls[0]
    assert "dbo.vw_ApprovedRejectionDetail" in query
    assert params["limit"] == 2


def test_filter_date_range_is_checked_before_database_access():
    factory = FakeSessionFactory({})

    try:
        SQLAnalyticsService(factory).summary(
            AnalyticsFilters(start_date=date(2026, 2, 1), end_date=date(2026, 1, 1))
        )
    except ValueError as exc:
        assert "start_date" in str(exc)
    else:
        raise AssertionError("Invalid date range should be rejected.")

    assert not factory.calls


def test_reporting_views_filter_to_approved_records_and_prevent_double_counting():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    sql = (root / "src" / "database" / "sql" / "views.sql").read_text(encoding="utf-8")

    assert "p.RecordStatus = ''Approved''" in sql
    assert "p.ValidationStatus = ''Approved''" in sql
    assert "h.RecordStatus = ''Active''" in sql
    assert "h2.ValidationStatus = ''Approved''" in sql
    assert "h.RecordType = ''shift_total'' AND NOT EXISTS" in sql
    assert "p.SourceFileName" in sql
    assert "dbo.vw_ApprovedRejectionDetail" in sql
    assert "dbo.vw_ApprovedBreakdownDetail" in sql
    for view_name in (
        "vw_DailyProduction",
        "vw_MonthlyProduction",
        "vw_QuarterlyProduction",
        "vw_MachinePerformance",
        "vw_ShiftPerformance",
        "vw_ComponentPerformance",
        "vw_RejectionAnalysis",
        "vw_BreakdownAnalysis",
        "vw_ProductionSummary",
    ):
        assert f"dbo.{view_name}" in sql
    assert "DROP VIEW" not in sql.upper()
    assert "TRUNCATE TABLE" not in sql.upper()


def test_hourly_trend_keeps_production_date_shift_and_hour_dimensions():
    factory = FakeSessionFactory(
        {
            "WITH Buckets AS": [
                {
                    "ProductionDate": date(2026, 2, 3),
                    "ShiftNumber": 2,
                    "HourNumber": 3,
                    "TotalProductionShots": 25,
                    "TotalOKShots": 23,
                    "TotalRejectedShots": 2,
                    "TotalBreakdownMinutes": 5,
                    "ProductionRows": 1,
                    "TotalBuckets": 1,
                }
            ]
        }
    )

    result = SQLAnalyticsService(factory).trend("hourly", AnalyticsFilters(), limit=10)

    assert result["items"][0]["production_date"] == "2026-02-03"
    assert result["items"][0]["shift_number"] == 2
    assert result["items"][0]["hour_number"] == 3
    assert result["items"][0]["total_production_shots"] == 25


def test_period_comparisons_use_matching_elapsed_periods_and_ignore_date_filter():
    factory = FakeSessionFactory(
        {
            "AS PreviousQTD": [
                {"MTD": 150, "PreviousMTD": 100, "QTD": 300, "PreviousQTD": 200, "YTD": 600}
            ]
        }
    )
    filters = AnalyticsFilters(
        start_date=date(2025, 1, 1), end_date=date(2025, 1, 31), machine_id="M-1"
    )

    result = SQLAnalyticsService(factory).periods(filters, date(2026, 3, 15))

    assert result["month_to_date_shots"] == 150
    assert result["month_over_month_growth_percentage"] == 50
    assert result["quarter_over_quarter_growth_percentage"] == 50
    assert result["year_to_date_shots"] == 600
    query, params = factory.calls[0]
    assert "ProductionDate >= :start_date" not in query
    assert params["machine_id"] == "M-1"
    assert params["prior_month_start"] == date(2026, 2, 1)
    assert params["prior_month_end"] == date(2026, 2, 15)
    assert params["prior_quarter_start"] == date(2025, 10, 1)
    assert params["prior_quarter_end"] == date(2025, 12, 15)


def test_production_history_returns_shift_rows_and_bound_pagination():
    factory = FakeSessionFactory(
        {
            "ORDER BY ProductionDate DESC": [
                {
                    "ProductionID": 12,
                    "SourceFileName": "report.png",
                    "ProductionDate": date(2026, 2, 3),
                    "MachineID": "M-1",
                    "ShiftNumber": 2,
                    "ComponentName": "Part A",
                    "OperatorName": "Operator A",
                    "CavityCount": 2,
                    "ProductionTarget": 100,
                    "TargetUnit": "shots",
                    "TotalProductionShots": 90,
                    "TotalOKShots": 86,
                    "TotalRejectedShots": 4,
                    "TotalBreakdownMinutes": 10,
                    "MachineAvailabilityPercentage": None,
                    "ProductionRows": 7,
                    "TotalRows": 8,
                }
            ]
        }
    )

    result = SQLAnalyticsService(factory).history(AnalyticsFilters(machine_id="M-1"), limit=1, offset=2)

    assert result["items"][0]["production_id"] == 12
    assert result["items"][0]["production_date"] == "2026-02-03"
    assert result["items"][0]["total_production_shots"] == 90
    assert result["total"] == 8
    assert factory.calls[0][1]["machine_id"] == "M-1"
    assert factory.calls[0][1]["offset"] == 2


def test_production_detail_reads_only_the_requested_id():
    factory = FakeSessionFactory(
        {
            "WHERE ProductionID = :production_id": [
                {
                    "ProductionID": 12,
                    "SourceFileName": "report.png",
                    "ProductionDate": date(2026, 2, 3),
                    "MachineID": "M-1",
                    "ShiftNumber": 2,
                    "ComponentName": "Part A",
                    "OperatorName": "Operator A",
                    "CavityCount": 2,
                    "ProductionTarget": 100,
                    "TargetUnit": "shots",
                    "TotalProductionShots": 90,
                    "TotalOKShots": 86,
                    "TotalRejectedShots": 4,
                    "TotalBreakdownMinutes": 10,
                    "MachineAvailabilityPercentage": None,
                    "ProductionRows": 7,
                }
            ]
        }
    )

    result = SQLAnalyticsService(factory).production_detail(12)

    assert result["production_id"] == 12
    assert result["shifts"][0]["shift_number"] == 2
    assert factory.calls[0][1] == {"production_id": 12}


def test_analytics_routes_require_auth_and_validate_filters(tmp_path):
    generated_periods = []
    report_root = tmp_path / "Output" / "reports"
    report_root.mkdir(parents=True)
    report_file = report_root / "synthetic-report.xlsx"
    report_file.write_bytes(b"synthetic-xlsx-content")
    outside_file = tmp_path / "outside-report.xlsx"
    outside_file.write_bytes(b"outside")

    class FakeAnalytics:
        def summary(self, filters):
            return {"machine_id": filters.machine_id, "total_production_shots": 24}

        def grouped(self, dimension, filters, limit, offset):
            return {"dimension": dimension, "limit": limit, "offset": offset, "items": []}

        def rejection(self, filters, limit, offset):
            return {"items": [], "total": 0, "limit": limit, "offset": offset}

        def breakdown(self, filters, limit, offset):
            return {"items": [], "total": 0, "limit": limit, "offset": offset}

        def trend(self, period, filters, limit, offset):
            return {"period": period, "items": [], "total": 0, "limit": limit, "offset": offset}

        def periods(self, filters, as_of_date):
            return {"as_of_date": as_of_date.isoformat() if as_of_date else "today"}

        def history(self, filters, limit, offset):
            return {"items": [], "total": 0, "limit": limit, "offset": offset}

        def production_detail(self, production_id):
            return None

    class FakeGenerator:
        def generate(self, period):
            generated_periods.append(period)
            return {"report_id": 31, "report_type": period.report_type, "file_name": f"{period.file_stem}.xlsx"}

    class FakeHistory:
        def list(self, limit, offset):
            return {"items": [{"report_id": 31, "file_name": "synthetic-report.xlsx"}], "total": 1, "limit": limit, "offset": offset}

        def get(self, report_id):
            if report_id == 31:
                return {"report_id": 31, "file_path": str(report_file)}
            if report_id == 32:
                return {"report_id": 32, "file_path": str(outside_file)}
            return None

    class FakeEmailService:
        def send_report(self, report_id, recipients, dry_run):
            return {"report_id": report_id, "email_status": "DryRun", "dry_run": dry_run}

        def send_test_email(self, recipients, dry_run):
            return {"email_status": "DryRun", "dry_run": dry_run}

    settings = Settings(base_dir=tmp_path, api_key="analytics-secret", sql_enabled=True)
    app = create_app(
        settings=settings,
        database_repository_factory=lambda: None,
        analytics_service_factory=lambda: FakeAnalytics(),
        report_generator_factory=lambda: FakeGenerator(),
        report_history_repository_factory=lambda: FakeHistory(),
        email_service_factory=lambda: FakeEmailService(),
    )
    client = TestClient(app)

    denied = client.get("/api/v1/analytics/summary")
    assert denied.status_code == 401

    response = client.get(
        "/api/v1/analytics/summary?machine_id=M-2",
        headers={"X-API-Key": "analytics-secret"},
    )
    assert response.status_code == 200
    assert response.json()["data"]["machine_id"] == "M-2"
    assert response.json()["source"] == "sql_server"

    metrics = client.get(
        "/api/v1/analytics/metrics",
        headers={"X-API-Key": "analytics-secret"},
    )
    assert metrics.status_code == 200
    assert metrics.json()["data"]["redis_enabled"] is False
    assert metrics.json()["data"]["total_image_requests"] == 0

    invalid_shift = client.get(
        "/api/v1/analytics/shift?shift_number=4",
        headers={"X-API-Key": "analytics-secret"},
    )
    assert invalid_shift.status_code == 422
    assert invalid_shift.json()["error"]["code"] == "invalid_request"

    periods = client.get(
        "/api/v1/analytics/periods?as_of_date=2026-03-15",
        headers={"X-API-Key": "analytics-secret"},
    )
    assert periods.status_code == 200
    assert periods.json()["data"]["as_of_date"] == "2026-03-15"

    history = client.get(
        "/api/v1/production?machine_id=M-2&limit=2",
        headers={"X-API-Key": "analytics-secret"},
    )
    assert history.status_code == 200
    assert history.json()["data"]["limit"] == 2

    missing_detail = client.get(
        "/api/v1/production/9999",
        headers={"X-API-Key": "analytics-secret"},
    )
    assert missing_detail.status_code == 404
    assert missing_detail.json()["error"]["code"] == "production_not_found"

    generated = client.post(
        "/api/v1/reports/monthly?year=2026&month=2",
        headers={"X-API-Key": "analytics-secret"},
    )
    assert generated.status_code == 201
    assert generated.json()["data"]["report_id"] == 31
    assert generated_periods[-1].start_date == date(2026, 2, 1)

    invalid_period = client.post(
        "/api/v1/reports/quarterly?year=2026&quarter=5",
        headers={"X-API-Key": "analytics-secret"},
    )
    assert invalid_period.status_code == 422

    report_history = client.get(
        "/api/v1/reports/history?limit=5",
        headers={"X-API-Key": "analytics-secret"},
    )
    assert report_history.status_code == 200
    assert report_history.json()["data"]["items"][0]["report_id"] == 31

    download = client.get(
        "/api/v1/reports/download/31",
        headers={"X-API-Key": "analytics-secret"},
    )
    assert download.status_code == 200
    assert download.content == b"synthetic-xlsx-content"

    outside_download = client.get(
        "/api/v1/reports/download/32",
        headers={"X-API-Key": "analytics-secret"},
    )
    assert outside_download.status_code == 403

    email_dry_run = client.post(
        "/api/v1/reports/send-email",
        headers={"X-API-Key": "analytics-secret"},
        json={"report_id": 31, "recipients": ["ops@example.test"], "dry_run": True},
    )
    assert email_dry_run.status_code == 200
    assert email_dry_run.json()["data"]["email_status"] == "DryRun"

    test_email = client.post(
        "/api/v1/reports/test-email",
        headers={"X-API-Key": "analytics-secret"},
        json={"recipients": ["ops@example.test"]},
    )
    assert test_email.status_code == 200
    assert test_email.json()["data"]["dry_run"] is True
