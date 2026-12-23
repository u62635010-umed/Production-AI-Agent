from __future__ import annotations

from datetime import date
from hashlib import sha256
from pathlib import Path

import pytest
from openpyxl import load_workbook

from src.reporting.excel import ReportAlreadyExistsError, generate_excel_report
from src.reporting.periods import monthly_period, previous_complete_month, previous_complete_quarter, quarterly_period
from src.reporting.service import ProductionReportGenerator


def sample_data() -> dict:
    daily_item = {
        "period_start": "2026-02-01",
        "total_production_shots": 100,
        "total_ok_shots": 92,
        "total_rejected_shots": 8,
        "breakdown_minutes": 12,
    }
    machine_item = {
        "key": "M-1",
        "total_production_shots": 100,
        "total_ok_shots": 92,
        "total_rejected_shots": 8,
        "production_target_shots": 120,
        "target_achievement_percentage": 83.33,
    }
    empty = {"items": []}
    return {
        "summary": {
            "total_production_shots": 100,
            "total_ok_shots": 92,
            "total_rejected_shots": 8,
            "rejection_percentage": 8.0,
            "quality_percentage": 92.0,
            "breakdown_minutes": 12,
            "production_target_shots": 120,
            "target_achievement_percentage": 83.33,
            "machine_availability_percentage": None,
            "theoretical_production_pieces": 200,
            "data_completeness": {
                "rows_with_total_shots": 8,
                "rows_with_ok_shots": 8,
                "rows_with_rejected_shots": 8,
                "rows_with_cavity_count": 8,
            },
        },
        "previous_summary": {"total_production_shots": 90, "total_ok_shots": 84},
        "machine": {"items": [machine_item]},
        "shift": {"items": [{**machine_item, "key": 1}]},
        "component": {"items": [{**machine_item, "key": "Part A"}]},
        "rejection": {"items": [{"code": "R1", "description": "Cold shut", "quantity_or_minutes": 8, "percentage": 100, "cumulative_percentage": 100}]},
        "breakdown": empty,
        "daily": {"items": [daily_item]},
        "monthly": empty,
        "quarterly": empty,
        "hourly": empty,
        "details": [
            {
                "production_id": 1,
                "production_date": "2026-02-01",
                "machine_id": "M-1",
                "shift_number": 1,
                "component_name": "Part A",
                "cavity_count": 2,
                "operator_name": "Synthetic Operator",
                "record_type": "hourly",
                "hour_number": 1,
                "hour_start_datetime": "2026-02-01T07:00:00+05:30",
                "hour_end_datetime": "2026-02-01T08:00:00+05:30",
                "shot_counter": 100,
                "total_shots": 100,
                "ok_shots": 92,
                "rejected_shots": 8,
                "type_of_rejection": "Cold shut",
                "rejection_code": "R1",
                "type_of_breakdown": None,
                "breakdown_code": None,
                "breakdown_minutes": 12,
                "field_status_json": "{}",
            }
        ],
    }


def test_previous_complete_month_handles_year_boundary():
    period = previous_complete_month(date(2026, 1, 15))

    assert period.start_date == date(2025, 12, 1)
    assert period.end_date == date(2025, 12, 31)
    assert period.file_stem == "Production_Monthly_2025_12"
    assert period.previous_start_date == date(2025, 11, 1)


def test_previous_complete_quarter_handles_year_boundary():
    period = previous_complete_quarter(date(2026, 1, 1))

    assert period.label == "Q4 2025"
    assert period.start_date == date(2025, 10, 1)
    assert period.end_date == date(2025, 12, 31)
    assert period.previous_start_date == date(2025, 7, 1)


def test_requested_month_and_quarter_periods_validate_boundaries():
    assert monthly_period(2024, 2).end_date == date(2024, 2, 29)
    assert quarterly_period(2026, 2).end_date == date(2026, 6, 30)
    with pytest.raises(ValueError):
        monthly_period(2026, 13)
    with pytest.raises(ValueError):
        quarterly_period(2026, 0)


def test_monthly_report_contains_required_sheets_filters_and_charts(tmp_path):
    period = monthly_period(2026, 2)
    path = generate_excel_report(period, tmp_path, sample_data())

    workbook = load_workbook(path, data_only=False)
    assert workbook.sheetnames == [
        "Executive Summary",
        "Production Summary",
        "Machine Performance",
        "Shift Performance",
        "Component Analysis",
        "Rejection Analysis",
        "Breakdown Analysis",
        "Target vs Actual",
        "Production Trends",
        "Detailed Production Data",
    ]
    assert workbook["Production Summary"].freeze_panes == "A5"
    assert workbook["Production Summary"].auto_filter.ref.startswith("A4:")
    assert len(workbook["Production Trends"]._charts) == 1
    assert len(workbook["Target vs Actual"]._charts) == 1
    assert workbook["Executive Summary"]["B10"].value == 100
    workbook.close()

    original_hash = sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ReportAlreadyExistsError):
        generate_excel_report(period, tmp_path, sample_data())
    assert sha256(path.read_bytes()).hexdigest() == original_hash


class FakeAnalytics:
    def __init__(self, fail_details=False):
        self.fail_details = fail_details

    def summary(self, _filters):
        return sample_data()["summary"]

    def grouped(self, dimension, _filters, limit, offset):
        response = sample_data()[dimension]
        return {**response, "total": len(response["items"]), "limit": limit, "offset": offset}

    def rejection(self, _filters, limit, offset):
        return {**sample_data()["rejection"], "limit": limit, "offset": offset}

    def breakdown(self, _filters, limit, offset):
        return {**sample_data()["breakdown"], "limit": limit, "offset": offset}

    def trend(self, period, _filters, limit, offset):
        return {**sample_data()[period], "period": period, "total": len(sample_data()[period]["items"]), "limit": limit, "offset": offset}

    def detailed_rows(self, _filters):
        if self.fail_details:
            raise RuntimeError("synthetic report query failure")
        return sample_data()["details"]


class FakeHistory:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def create(self, report_type, start_date, end_date, file_path):
        self.calls.append((report_type, start_date, end_date, file_path))
        if self.fail:
            raise RuntimeError("synthetic history failure")
        return 42


def test_report_generator_records_history_after_writing_report(tmp_path):
    history = FakeHistory()
    generator = ProductionReportGenerator(FakeAnalytics(), history, tmp_path)
    period = monthly_period(2026, 2)

    result = generator.generate(period)

    assert result["report_id"] == 42
    assert result["report_type"] == "monthly"
    assert (tmp_path / result["file_name"]).is_file()
    assert history.calls[0][:3] == ("monthly", date(2026, 2, 1), date(2026, 2, 28))


def test_report_generator_removes_its_file_if_history_commit_fails(tmp_path):
    history = FakeHistory(fail=True)
    generator = ProductionReportGenerator(FakeAnalytics(), history, tmp_path)
    period = monthly_period(2026, 2)

    with pytest.raises(RuntimeError, match="history failure"):
        generator.generate(period)

    assert not (tmp_path / f"{period.file_stem}.xlsx").exists()
