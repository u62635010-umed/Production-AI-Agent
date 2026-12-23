from __future__ import annotations

from datetime import date

import pytest

from src.database.models import (
    BreakdownMaster,
    HourlyProduction,
    MachineMaster,
    ProductionHeader,
    RejectionMaster,
    ShiftProduction,
)
from src.database.repository import (
    DatabaseSaveResult,
    MasterDataError,
    RecordConflictError,
    SQLProductionRepository,
)


def report_data(rejection_code: str | None = None) -> dict:
    return {
        "production_date": "2026-11-16",
        "machine_id": "M-10",
        "shifts": [{"shift_number": 3, "component_name": "Shift Three Part", "target": 100}],
        "records": [
            {
                "record_type": "hourly",
                "shift_number": 3,
                "hour_number": 8,
                "shot_counter": 1000,
                "total_shots": 10,
                "ok_shots": 9,
                "rejected_shots": 1,
                "rejection_code": rejection_code,
                "breakdown_minutes": 0,
            }
        ],
    }


class FakeResult:
    def __init__(self, rows=()):
        self.rows = rows

    def all(self):
        return self.rows


class FakeTransaction:
    def __init__(self, session):
        self.session = session

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.session.rolled_back = exc_type is not None
        self.session.committed = exc_type is None
        return False


class FakeSession:
    def __init__(self, existing=None, active_rows=(), masters=None, parent=None):
        self.existing = existing
        self.active_rows = list(active_rows)
        self.masters = masters or {}
        self.parent = parent
        self.added = []
        self.committed = False
        self.rolled_back = False
        self.scalar_count = 0
        self.next_id = 10

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def begin(self):
        return FakeTransaction(self)

    def scalar(self, _statement):
        self.scalar_count += 1
        if self.scalar_count == 1:
            return self.existing
        return None

    def execute(self, _statement):
        return FakeResult(self.active_rows)

    def get(self, model, key):
        if model is MachineMaster:
            return self.masters.get((MachineMaster, key))
        if model in {RejectionMaster, BreakdownMaster}:
            return self.masters.get((model, key))
        if model is ProductionHeader and self.parent and self.parent.production_id == key:
            return self.parent
        return None

    def add(self, item):
        self.added.append(item)

    def flush(self):
        for item in self.added:
            for attribute in ("production_id", "shift_production_id", "hourly_production_id", "rejection_detail_id", "breakdown_detail_id"):
                if hasattr(item, attribute) and getattr(item, attribute) is None:
                    setattr(item, attribute, self.next_id)
                    self.next_id += 1


class FakeSessionFactory:
    def __init__(self, session):
        self.session = session

    def __call__(self):
        return self.session


def test_repository_saves_normalized_shift_hour_and_midnight_timestamp():
    session = FakeSession()
    repository = SQLProductionRepository(FakeSessionFactory(session))
    result = repository.save_confirmed_report(report_data(), "a" * 64, "three.png")

    assert session.committed is True
    assert session.rolled_back is False
    assert result.created is True
    assert result.excel_sync_status == "Pending"
    headers = [item for item in session.added if isinstance(item, ProductionHeader)]
    shifts = [item for item in session.added if isinstance(item, ShiftProduction)]
    hours = [item for item in session.added if isinstance(item, HourlyProduction)]
    assert len(headers) == len(shifts) == len(hours) == 1
    assert headers[0].production_date == date(2026, 11, 16)
    assert headers[0].excel_sync_status == "Pending"
    assert shifts[0].component_name == "Shift Three Part"
    assert hours[0].hour_start_datetime.isoformat() == "2026-11-17T06:00:00+05:30"
    assert hours[0].hour_end_datetime.isoformat() == "2026-11-17T07:00:00+05:30"


def test_repository_reuses_exact_existing_image_payload_without_duplicate_writes():
    from src.database.adapter import build_database_payload

    payload = build_database_payload(report_data(), "b" * 64, "same.png")
    existing = ProductionHeader(
        production_id=22,
        production_date=payload.production_date,
        machine_id=payload.machine_id,
        image_hash="b" * 64,
        payload_hash=payload.payload_hash,
        source_file_name="same.png",
        field_status_json="{}",
        extraction_status="Completed",
        validation_status="Approved",
        record_status="Approved",
        excel_sync_status="Completed",
        excel_record_count=1,
    )
    session = FakeSession(existing=existing)
    result = SQLProductionRepository(FakeSessionFactory(session)).save_confirmed_report(report_data(), "b" * 64, "same.png")

    assert result == DatabaseSaveResult(22, False, "Completed", 1, 1)
    assert session.added == []
    assert session.committed is True


def test_missing_master_data_rolls_back_the_sql_transaction():
    session = FakeSession()
    repository = SQLProductionRepository(FakeSessionFactory(session))

    with pytest.raises(MasterDataError, match="rejection"):
        repository.save_confirmed_report(report_data("R-TEST"), "c" * 64, "master-test.png")

    assert session.rolled_back is True
    assert session.committed is False
    assert not any(isinstance(item, HourlyProduction) for item in session.added)


def test_duplicate_active_record_is_rejected_without_correction_permission():
    old_row = HourlyProduction(
        record_type="hourly",
        hour_number=8,
        record_key="2026-11-16|m-10|shift:3|hour:8",
        record_status="Active",
    )
    parent = ProductionHeader(production_id=41, record_status="Approved")
    old_shift = ShiftProduction(production_id=41, shift_number=3)
    session = FakeSession(active_rows=[(old_row, old_shift, parent)])
    repository = SQLProductionRepository(FakeSessionFactory(session))

    with pytest.raises(RecordConflictError):
        repository.save_confirmed_report(report_data(), "d" * 64, "duplicate-hour.png")

    assert old_row.record_status == "Active"
    assert session.rolled_back is True


def test_explicit_correction_supersedes_old_active_row_and_links_new_header():
    old_row = HourlyProduction(
        record_type="hourly",
        hour_number=8,
        record_key="2026-11-16|m-10|shift:3|hour:8",
        record_status="Active",
    )
    parent = ProductionHeader(production_id=51, record_status="Approved")
    old_shift = ShiftProduction(production_id=51, shift_number=3)
    session = FakeSession(active_rows=[(old_row, old_shift, parent)], parent=parent)
    repository = SQLProductionRepository(FakeSessionFactory(session))

    result = repository.save_confirmed_report(report_data(), "e" * 64, "corrected-hour.png", allow_correction=True)
    new_header = next(item for item in session.added if isinstance(item, ProductionHeader))

    assert result.created is True
    assert old_row.record_status == "Superseded"
    assert parent.record_status == "Superseded"
    assert new_header.correction_of_production_id == 51
    assert session.committed is True

