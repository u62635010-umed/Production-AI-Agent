from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import json

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from src.database.adapter import DatabaseReportPayload, build_database_payload
from src.database.models import (
    BreakdownDetail,
    BreakdownMaster,
    HourlyProduction,
    MachineMaster,
    ProductionHeader,
    RejectionDetail,
    RejectionMaster,
    ShiftProduction,
)
from src.schemas import ProductionReport


class DuplicateImageError(RuntimeError):
    pass


class RecordConflictError(RuntimeError):
    def __init__(self, record_keys: list[str]):
        self.record_keys = record_keys
        super().__init__("Matching active production row(s) already exist.")


class MasterDataError(RuntimeError):
    def __init__(self, kind: str, codes: list[str]):
        self.kind = kind
        self.codes = codes
        super().__init__(f"Some {kind.lower()} codes are not configured in SQL Server master data.")


class ConcurrentDatabaseConflict(RuntimeError):
    pass


@dataclass(frozen=True)
class DatabaseSaveResult:
    production_id: int
    created: bool
    excel_sync_status: str
    excel_record_count: int
    expected_record_count: int


class SQLProductionRepository:
    """Transactional SQL Server persistence for reviewed production reports."""

    def __init__(self, session_factory: sessionmaker[Session]):
        self.session_factory = session_factory

    def save_confirmed_report(
        self,
        report: ProductionReport | dict,
        image_hash: str,
        source_file_name: str,
        allow_correction: bool = False,
    ) -> DatabaseSaveResult:
        payload = build_database_payload(report, image_hash, source_file_name)
        try:
            return self._save_payload(payload, image_hash.lower(), allow_correction)
        except IntegrityError as exc:
            raise ConcurrentDatabaseConflict(
                "A matching image or production row was committed by another request."
            ) from exc

    def find_by_image_hash(
        self,
        report: ProductionReport | dict,
        image_hash: str,
        source_file_name: str,
    ) -> DatabaseSaveResult | None:
        payload = build_database_payload(report, image_hash, source_file_name)
        with self.session_factory() as session:
            existing = session.scalar(select(ProductionHeader).where(ProductionHeader.image_hash == image_hash.lower()))
            if existing is None:
                return None
            if existing.payload_hash != payload.payload_hash:
                raise DuplicateImageError(
                    "The uploaded image is already stored with a different confirmed payload."
                )
            return DatabaseSaveResult(
                production_id=existing.production_id,
                created=False,
                excel_sync_status=existing.excel_sync_status,
                excel_record_count=existing.excel_record_count,
                expected_record_count=len(payload.records),
            )

    def _save_payload(
        self,
        payload: DatabaseReportPayload,
        image_hash: str,
        allow_correction: bool,
    ) -> DatabaseSaveResult:
        with self.session_factory() as session, session.begin():
            existing = session.scalar(select(ProductionHeader).where(ProductionHeader.image_hash == image_hash))
            if existing is not None:
                if existing.payload_hash != payload.payload_hash:
                    raise DuplicateImageError(
                        "The uploaded image is already stored with a different confirmed payload."
                    )
                return DatabaseSaveResult(
                    production_id=existing.production_id,
                    created=False,
                    excel_sync_status=existing.excel_sync_status,
                    excel_record_count=existing.excel_record_count,
                    expected_record_count=len(payload.records),
                )

            record_keys = [record.record_key for record in payload.records]
            active_rows: list[tuple[HourlyProduction, ShiftProduction, ProductionHeader]] = []
            if record_keys:
                active_rows = list(
                    session.execute(
                        select(HourlyProduction, ShiftProduction, ProductionHeader)
                        .join(ShiftProduction, HourlyProduction.shift_production_id == ShiftProduction.shift_production_id)
                        .join(ProductionHeader, ShiftProduction.production_id == ProductionHeader.production_id)
                        .where(
                            HourlyProduction.record_key.in_(record_keys),
                            HourlyProduction.record_status == "Active",
                        )
                    ).all()
                )
            if active_rows and not allow_correction:
                raise RecordConflictError(sorted({row.record_key for row, _, _ in active_rows}))

            correction_parent_ids = sorted({header.production_id for _, _, header in active_rows})
            for row, _, header in active_rows:
                row.record_status = "Superseded"
            if active_rows:
                session.flush()  # Release the filtered unique active-record index before inserting corrections.
                for parent_id in correction_parent_ids:
                    parent = session.get(ProductionHeader, parent_id)
                    still_active = session.scalar(
                        select(HourlyProduction.hourly_production_id)
                        .join(ShiftProduction, HourlyProduction.shift_production_id == ShiftProduction.shift_production_id)
                        .where(
                            ShiftProduction.production_id == parent_id,
                            HourlyProduction.record_status == "Active",
                        )
                        .limit(1)
                    )
                    if parent is not None and still_active is None:
                        parent.record_status = "Superseded"

            machine = session.get(MachineMaster, payload.machine_id)
            if machine is None:
                session.add(MachineMaster(machine_id=payload.machine_id, machine_name=None, is_active=True))

            header = ProductionHeader(
                production_date=payload.production_date,
                machine_id=payload.machine_id,
                image_hash=image_hash.lower(),
                payload_hash=payload.payload_hash,
                source_file_name=payload.source_file_name,
                field_status_json=json.dumps(payload.field_status, ensure_ascii=False),
                extraction_status="Completed",
                validation_status="Approved",
                record_status="Approved",
                correction_of_production_id=correction_parent_ids[0] if correction_parent_ids else None,
                excel_sync_status="Pending",
                excel_record_count=0,
                approved_at=datetime.now(UTC),
            )
            session.add(header)
            session.flush()

            shift_rows: dict[int, ShiftProduction] = {}
            for shift_data in payload.shifts:
                shift_row = ShiftProduction(
                    production_id=header.production_id,
                    shift_number=shift_data.shift_number,
                    component_name=shift_data.component_name,
                    cavity_count=shift_data.cavity_count,
                    production_target=shift_data.production_target,
                    target_unit=shift_data.target_unit,
                    heat_number=shift_data.heat_number,
                    operator_name=shift_data.operator_name,
                    operator_signature=shift_data.operator_signature,
                    shift_ic_signature=shift_data.shift_ic_signature,
                    shift_start_time=shift_data.shift_start_time,
                    shift_end_time=shift_data.shift_end_time,
                    remarks=shift_data.remarks,
                )
                shift_rows[shift_data.shift_number] = shift_row
                session.add(shift_row)

            session.flush()
            self._validate_master_codes(session, payload)

            for record_data in payload.records:
                shift_row = shift_rows.get(record_data.shift_number)
                if record_data.shift_number is not None and shift_row is None:
                    raise ValueError("SQL adapter did not create the referenced shift row.")
                hourly_row = HourlyProduction(
                    shift_production_id=shift_row.shift_production_id if shift_row else None,
                    record_type=record_data.record_type,
                    hour_number=record_data.hour_number,
                    record_key=record_data.record_key,
                    field_status_json=json.dumps(record_data.field_status, ensure_ascii=False),
                    hour_start_datetime=record_data.hour_start_datetime,
                    hour_end_datetime=record_data.hour_end_datetime,
                    shot_counter=record_data.shot_counter,
                    total_shots=record_data.total_shots,
                    ok_shots=record_data.ok_shots,
                    rejected_shots=record_data.rejected_shots,
                    total_breakdown_minutes=record_data.total_breakdown_minutes,
                    validation_status="Approved",
                    record_status="Active",
                    type_of_rejection=record_data.type_of_rejection,
                    rejection_code=record_data.rejection_code,
                    rejection_reason=record_data.rejection_reason,
                    type_of_breakdown=record_data.type_of_breakdown,
                    breakdown_code=record_data.breakdown_code,
                    breakdown_reason=record_data.breakdown_reason,
                    produced_parts=record_data.produced_parts,
                    remarks=record_data.remarks,
                )
                session.add(hourly_row)
                for detail in record_data.rejection_details:
                    session.add(
                        RejectionDetail(
                            hourly_record=hourly_row,
                            rejection_code=detail["code"],
                            rejection_quantity=detail["quantity"],
                        )
                    )
                for detail in record_data.breakdown_details:
                    session.add(
                        BreakdownDetail(
                            hourly_record=hourly_row,
                            breakdown_code=detail["code"],
                            breakdown_minutes=detail["minutes"],
                        )
                    )
            session.flush()
            return DatabaseSaveResult(
                production_id=header.production_id,
                created=True,
                excel_sync_status=header.excel_sync_status,
                excel_record_count=header.excel_record_count,
                expected_record_count=len(payload.records),
            )

    @staticmethod
    def _validate_master_codes(session: Session, payload: DatabaseReportPayload) -> None:
        rejection_codes = {
            detail["code"] for row in payload.records for detail in row.rejection_details
        }
        breakdown_codes = {
            detail["code"] for row in payload.records for detail in row.breakdown_details
        }
        missing_rejections = [
            code for code in rejection_codes
            if (master := session.get(RejectionMaster, code)) is None or not master.is_active
        ]
        missing_breakdowns = [
            code for code in breakdown_codes
            if (master := session.get(BreakdownMaster, code)) is None or not master.is_active
        ]
        if missing_rejections:
            raise MasterDataError("rejection", sorted(missing_rejections))
        if missing_breakdowns:
            raise MasterDataError("breakdown", sorted(missing_breakdowns))

    def mark_excel_synced(self, production_id: int, record_count: int) -> None:
        if record_count < 0:
            raise ValueError("Excel record count cannot be negative.")
        with self.session_factory() as session, session.begin():
            header = session.get(ProductionHeader, production_id)
            if header is None:
                raise LookupError("Production record was not found in SQL Server.")
            header.excel_sync_status = "Completed"
            header.excel_record_count = record_count
            header.updated_at = datetime.now(UTC)

    def mark_excel_failed(self, production_id: int) -> None:
        with self.session_factory() as session, session.begin():
            header = session.get(ProductionHeader, production_id)
            if header is None:
                raise LookupError("Production record was not found in SQL Server.")
            if header.excel_sync_status != "Completed":
                header.excel_sync_status = "Failed"
                header.updated_at = datetime.now(UTC)
