from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import hashlib
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from src.form_constants import SHIFT_TIME_RANGES
from src.schemas import ProductionReport
from src.validation import field_status, validate_report


LOCAL_TIMEZONE = ZoneInfo("Asia/Kolkata")
REPORT_NUMERIC_FIELDS = ("number_of_cavities", "target")


@dataclass(frozen=True)
class DatabaseShiftPayload:
    shift_number: int
    component_name: str | None
    cavity_count: int | None
    production_target: int | None
    target_unit: str | None
    heat_number: str | None
    operator_name: str | None
    operator_signature: str | None
    shift_ic_signature: str | None
    shift_start_time: datetime
    shift_end_time: datetime
    remarks: str | None
    field_status: dict[str, str]


@dataclass(frozen=True)
class DatabaseRecordPayload:
    record_type: str
    shift_number: int | None
    hour_number: int | None
    record_key: str
    hour_start_datetime: datetime | None
    hour_end_datetime: datetime | None
    shot_counter: int | None
    total_shots: int | None
    ok_shots: int | None
    rejected_shots: int | None
    total_breakdown_minutes: int | None
    type_of_rejection: str | None
    rejection_code: str | None
    rejection_reason: str | None
    type_of_breakdown: str | None
    breakdown_code: str | None
    breakdown_reason: str | None
    produced_parts: int | None
    remarks: str | None
    rejection_details: tuple[dict, ...]
    breakdown_details: tuple[dict, ...]
    field_status: dict[str, str]


@dataclass(frozen=True)
class DatabaseReportPayload:
    production_date: date
    machine_id: str
    payload_hash: str
    source_file_name: str
    field_status: dict[str, str]
    shifts: tuple[DatabaseShiftPayload, ...]
    records: tuple[DatabaseRecordPayload, ...]


def _business_status(value, path: str, missing: list[str], review: list[str], short_name: str) -> str:
    if path.startswith("shifts["):
        missing = [item for item in missing if str(item).lower().startswith(path.lower())]
        review = [item for item in review if str(item).lower().startswith(path.lower())]
    raw_status = field_status(value, path, missing, review, short_name)
    if raw_status == "uncertain":
        notes = " ".join(review).lower()
        return "Unreadable" if "unreadable" in notes else "Review Required"
    if raw_status == "missing":
        return "Blank"
    if raw_status == "confirmed":
        return "Observed"
    return "Not Present"


def _shift_bounds(production_date: date, shift_number: int) -> tuple[datetime, datetime]:
    try:
        start_label, end_label = SHIFT_TIME_RANGES[shift_number].split(" to ")
    except (KeyError, ValueError) as exc:
        raise ValueError("Shift number must be 1, 2, or 3.") from exc
    start_time = datetime.strptime(start_label, "%I:%M %p").time()
    end_time = datetime.strptime(end_label, "%I:%M %p").time()
    start = datetime.combine(production_date, start_time, tzinfo=LOCAL_TIMEZONE)
    end_date = production_date + timedelta(days=1) if end_time <= start_time else production_date
    end = datetime.combine(end_date, end_time, tzinfo=LOCAL_TIMEZONE)
    return start, end


def _hour_bounds(shift_start: datetime, shift_end: datetime, hour_number: int) -> tuple[datetime, datetime]:
    if hour_number not in range(1, 9):
        raise ValueError("Hourly records require an hour number from 1 through 8.")
    start = shift_start + timedelta(hours=hour_number - 1)
    end = min(start + timedelta(hours=1), shift_end)
    if end <= start:
        raise ValueError("The hourly row falls outside the configured shift time range.")
    return start, end


def _record_key(production_date: date, machine_id: str, record: dict) -> str:
    kind = record.get("record_type", "hourly")
    shift = record.get("shift_number")
    if kind == "hourly":
        identity = f"hour:{record.get('hour_number')}"
        if shift is None:
            raise ValueError("Hourly production requires a shift number.")
        suffix = f"shift:{shift}|{identity}"
    elif kind == "shift_total":
        if shift is None:
            raise ValueError("Shift totals require a shift number.")
        suffix = f"shift:{shift}|total"
    else:
        suffix = "report"
    return f"{production_date.isoformat()}|{machine_id.strip().lower()}|{suffix.lower()}"


def _payload_hash(report: ProductionReport) -> str:
    canonical = json.dumps(report.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_database_payload(
    report: ProductionReport | dict,
    image_hash: str,
    source_file_name: str,
) -> DatabaseReportPayload:
    checked = validate_report(report)
    unresolved = list(checked.review_required) + [issue for row in checked.records for issue in row.review_required]
    if unresolved:
        raise ValueError("Resolve every uncertain field before saving to SQL Server.")
    if not checked.production_date:
        raise ValueError("A verified production date is required before saving to SQL Server.")
    if not checked.machine_id or not checked.machine_id.strip():
        raise ValueError("A verified machine ID is required before saving to SQL Server.")
    if not re.fullmatch(r"[a-fA-F0-9]{64}", image_hash or ""):
        raise ValueError("Image hash must be a 64-character SHA-256 value.")
    try:
        production_date = date.fromisoformat(checked.production_date)
    except ValueError as exc:
        raise ValueError("Production date must be a valid ISO date.") from exc

    machine_id = checked.machine_id.strip()
    safe_name = Path(source_file_name or "uploaded_image").name[:255]
    # Report-only placeholders remain an Excel compatibility behavior. SQL
    # analytics stores actual hourly and shift-total rows only.
    records = [record for record in checked.records if record.record_type != "report"]
    shift_lookup = {shift.shift_number: shift for shift in checked.shifts}
    shift_order_lookup = {shift.shift_number: index for index, shift in enumerate(checked.shifts)}
    shift_numbers = sorted(
        set(shift_lookup) | {record.shift_number for record in records if record.shift_number is not None}
    )
    missing = list(checked.missing_fields)
    review = list(checked.review_required)

    shift_payloads = []
    shift_intervals: dict[int, tuple[datetime, datetime]] = {}
    report_status: dict[str, str] = {
        field: _business_status(getattr(checked, field), field, missing, review, field)
        for field in ("production_date", "machine_id", "component_name", "number_of_cavities", "target", "target_unit", "operator_name")
    }
    for shift_number in shift_numbers:
        shift = shift_lookup.get(shift_number)
        shift_index = shift_order_lookup.get(shift_number, shift_numbers.index(shift_number))
        start, end = _shift_bounds(production_date, shift_number)
        shift_intervals[shift_number] = (start, end)
        shift_status = {}
        for field in ("component_name", "number_of_cavities", "target", "target_unit", "operator_name", "heat_number", "remarks"):
            value = getattr(shift, field, None) if shift else None
            path = f"shifts[{shift_index}].{field}"
            shift_status[field] = _business_status(value, path, missing, review, field)
        shift_payloads.append(
            DatabaseShiftPayload(
                shift_number=shift_number,
                component_name=shift.component_name if shift and shift.component_name is not None else checked.component_name,
                cavity_count=(shift.number_of_cavities if shift and shift.number_of_cavities is not None else checked.number_of_cavities),
                production_target=shift.target if shift and shift.target is not None else checked.target,
                target_unit=shift.target_unit if shift and shift.target_unit is not None else checked.target_unit,
                heat_number=shift.heat_number if shift else checked.heat_number,
                operator_name=shift.operator_name if shift and shift.operator_name is not None else checked.operator_name,
                operator_signature=shift.operator_signature if shift else None,
                shift_ic_signature=shift.shift_ic_signature if shift else None,
                shift_start_time=start,
                shift_end_time=end,
                remarks=shift.remarks if shift else None,
                field_status=shift_status,
            )
        )

    record_payloads = []
    for record_index, record_model in enumerate(records):
        record = record_model.model_dump(mode="json")
        record_missing = list(record.get("missing_fields", [])) + missing
        record_review = list(record.get("review_required", [])) + review
        shift_number = record.get("shift_number")
        hour_start = hour_end = None
        field_statuses = {}
        for field in (
            "hour_number", "shot_counter", "total_shots", "ok_shots", "rejected_shots",
            "produced_parts", "breakdown_minutes", "type_of_rejection", "rejection_code",
            "rejection_reason", "type_of_breakdown", "breakdown_code", "breakdown_reason",
        ):
            value = record.get(field)
            path = f"records[{record_index}].{field}"
            field_statuses[field] = _business_status(value, path, record_missing, record_review, field)
        if record.get("record_type") == "hourly":
            if shift_number not in shift_intervals:
                raise ValueError("Hourly record references a shift that is not present in the report.")
            hour_start, hour_end = _hour_bounds(*shift_intervals[shift_number], record["hour_number"])
            field_statuses["hour_start_datetime"] = "Calculated"
            field_statuses["hour_end_datetime"] = "Calculated"

        rejection_details: dict[str, dict] = {}
        for detail in record.get("rejection_details", []):
            code = (detail.get("code") or "").strip()
            quantity = detail.get("quantity")
            if code and quantity is not None:
                current = rejection_details.setdefault(code, {"code": code, "quantity": 0})
                current["quantity"] += quantity
        if record.get("rejection_code") and record.get("rejected_shots") is not None:
            code = record["rejection_code"].strip()
            current = rejection_details.setdefault(code, {"code": code, "quantity": 0})
            if not current["quantity"]:
                current["quantity"] = record["rejected_shots"]

        breakdown_details: dict[str, dict] = {}
        if record.get("breakdown_code") and record.get("breakdown_minutes") is not None:
            code = record["breakdown_code"].strip()
            breakdown_details[code] = {"code": code, "minutes": record["breakdown_minutes"]}

        record_payloads.append(
            DatabaseRecordPayload(
                record_type=record.get("record_type", "hourly"),
                shift_number=shift_number,
                hour_number=record.get("hour_number"),
                record_key=_record_key(production_date, machine_id, record),
                hour_start_datetime=hour_start,
                hour_end_datetime=hour_end,
                shot_counter=record.get("shot_counter"),
                total_shots=record.get("total_shots"),
                ok_shots=record.get("ok_shots"),
                rejected_shots=record.get("rejected_shots"),
                total_breakdown_minutes=record.get("breakdown_minutes"),
                type_of_rejection=record.get("type_of_rejection"),
                rejection_code=record.get("rejection_code"),
                rejection_reason=record.get("rejection_reason"),
                type_of_breakdown=record.get("type_of_breakdown"),
                breakdown_code=record.get("breakdown_code"),
                breakdown_reason=record.get("breakdown_reason"),
                produced_parts=record.get("produced_parts"),
                remarks=record.get("remarks"),
                rejection_details=tuple(rejection_details.values()),
                breakdown_details=tuple(breakdown_details.values()),
                field_status=field_statuses,
            )
        )

    return DatabaseReportPayload(
        production_date=production_date,
        machine_id=machine_id,
        payload_hash=_payload_hash(checked),
        source_file_name=safe_name,
        field_status={
            "report": report_status,
            "shifts": {str(shift.shift_number): shift.field_status for shift in shift_payloads},
        },
        shifts=tuple(shift_payloads),
        records=tuple(record_payloads),
    )
