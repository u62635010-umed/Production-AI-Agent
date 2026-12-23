from __future__ import annotations

from datetime import date, datetime

import pytest

from src.database.adapter import build_database_payload


def base_report() -> dict:
    return {
        "production_date": "2026-11-16",
        "machine_id": "M-10",
        "records": [
            {
                "record_type": "hourly",
                "shift_number": 3,
                "hour_number": 8,
                "shot_counter": 1000,
                "total_shots": 10,
                "ok_shots": 9,
                "rejected_shots": 1,
                "breakdown_minutes": 0,
            }
        ],
    }


def test_third_shift_hour_timestamps_cross_midnight_and_keep_production_date():
    payload = build_database_payload(base_report(), "a" * 64, "shift-three.png")

    assert payload.production_date == date(2026, 11, 16)
    shift = payload.shifts[0]
    row = payload.records[0]
    assert shift.shift_start_time == datetime.fromisoformat("2026-11-16T23:00:00+05:30")
    assert shift.shift_end_time == datetime.fromisoformat("2026-11-17T07:00:00+05:30")
    assert row.hour_start_datetime == datetime.fromisoformat("2026-11-17T06:00:00+05:30")
    assert row.hour_end_datetime == datetime.fromisoformat("2026-11-17T07:00:00+05:30")
    assert row.field_status["hour_start_datetime"] == "Calculated"


def test_first_shift_uses_the_eight_hour_form_schedule():
    report = {
        "production_date": "2026-11-16",
        "machine_id": "M-10",
        "records": [
            {
                "record_type": "hourly",
                "shift_number": 1,
                "hour_number": 8,
                "shot_counter": 100,
                "total_shots": 10,
                "ok_shots": 9,
                "rejected_shots": 1,
                "breakdown_minutes": 0,
            }
        ],
    }

    payload = build_database_payload(report, "f" * 64, "shift-one.png")

    assert payload.shifts[0].shift_start_time == datetime.fromisoformat("2026-11-16T07:00:00+05:30")
    assert payload.shifts[0].shift_end_time == datetime.fromisoformat("2026-11-16T15:00:00+05:30")
    assert payload.records[0].hour_start_datetime == datetime.fromisoformat("2026-11-16T14:00:00+05:30")
    assert payload.records[0].hour_end_datetime == datetime.fromisoformat("2026-11-16T15:00:00+05:30")


def test_shift_metadata_keeps_different_values_without_cross_shift_copy():
    report = {
        "production_date": "2026-11-16",
        "machine_id": "M-10",
        "shifts": [
            {"shift_number": 1, "component_name": "Part A", "number_of_cavities": 2, "target": 100, "operator_name": "One"},
            {"shift_number": 2, "component_name": "Part B", "number_of_cavities": 4, "target": 200, "operator_name": "Two"},
        ],
        "records": [
            {"record_type": "hourly", "shift_number": 1, "hour_number": 1, "total_shots": 10, "ok_shots": 9, "rejected_shots": 1},
            {"record_type": "hourly", "shift_number": 2, "hour_number": 1, "total_shots": 20, "ok_shots": 19, "rejected_shots": 1},
        ],
    }

    payload = build_database_payload(report, "b" * 64, "two-shifts.png")

    assert [(shift.component_name, shift.cavity_count, shift.production_target, shift.operator_name) for shift in payload.shifts] == [
        ("Part A", 2, 100, "One"),
        ("Part B", 4, 200, "Two"),
    ]


def test_database_adapter_preserves_missing_zero_and_rejection_details():
    report = base_report()
    report["missing_fields"] = ["records[0].shot_counter"]
    report["records"][0].update(
        {
            "shot_counter": None,
            "breakdown_minutes": 0,
            "rejection_code": "R1",
            "rejection_details": [{"code": "R1", "description": "Synthetic defect", "quantity": 1}],
        }
    )
    payload = build_database_payload(report, "c" * 64, "status-test.png")

    row = payload.records[0]
    assert row.shot_counter is None
    assert row.total_breakdown_minutes == 0
    assert row.field_status["shot_counter"] == "Blank"
    assert row.field_status["breakdown_minutes"] == "Observed"
    assert row.rejection_details == ({"code": "R1", "quantity": 1},)


def test_database_adapter_requires_verified_identity_and_resolved_review():
    with pytest.raises(ValueError, match="verified production date"):
        build_database_payload({"machine_id": "M-10", "records": []}, "d" * 64, "missing-date.png")

    report = base_report()
    report["review_required"] = ["machine_id: verify handwriting"]
    with pytest.raises(ValueError, match="Resolve every uncertain field"):
        build_database_payload(report, "e" * 64, "needs-review.png")
