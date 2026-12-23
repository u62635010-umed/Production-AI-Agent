from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from src.reporting.periods import ReportingPeriod


HEADER_COLOR = "1B5B70"
TITLE_COLOR = "12243A"


class ReportAlreadyExistsError(FileExistsError):
    pass


def _value(value: Any):
    if isinstance(value, (dict, list, tuple)):
        return str(value)
    return value


def _table_sheet(workbook: Workbook, name: str, title: str, headers: list[str], rows: list[list[Any]]):
    sheet = workbook.create_sheet(name)
    sheet.cell(1, 1, title)
    sheet.cell(1, 1).font = Font(size=16, bold=True, color="FFFFFF")
    sheet.cell(1, 1).fill = PatternFill("solid", fgColor=TITLE_COLOR)
    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max(1, len(headers)))
    sheet.cell(2, 1, "Generated (IST)")
    sheet.cell(2, 2, datetime.now(timezone(timedelta(hours=5, minutes=30))).isoformat(timespec="seconds"))
    sheet.append([])
    header_row = 4
    for column, label in enumerate(headers, 1):
        cell = sheet.cell(header_row, column, label)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=HEADER_COLOR)
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    for row in rows:
        sheet.append([_value(value) for value in row])
    sheet.freeze_panes = "A5"
    if headers:
        final_column = get_column_letter(len(headers))
        final_row = max(header_row, sheet.max_row)
        sheet.auto_filter.ref = f"A{header_row}:{final_column}{final_row}"
        for index, label in enumerate(headers, 1):
            values = [str(label)] + [str(sheet.cell(row, index).value or "") for row in range(5, sheet.max_row + 1)]
            width = min(42, max(12, max(len(value) for value in values) + 2))
            sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.row_dimensions[1].height = 26
    sheet.row_dimensions[4].height = 30
    return sheet


def _mapped_rows(items: list[dict], mapping: list[tuple[str, str]]) -> list[list[Any]]:
    return [[item.get(key) for key, _ in mapping] for item in items]


def generate_excel_report(
    period: ReportingPeriod,
    output_dir: Path,
    data: dict[str, Any],
) -> Path:
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{period.file_stem}.xlsx"
    if path.exists():
        raise ReportAlreadyExistsError(f"A report already exists for {period.label}: {path.name}")

    workbook = Workbook()
    workbook.remove(workbook.active)
    summary = data["summary"]
    previous = data["previous_summary"]
    executive_rows = [
        ["Reporting period", period.label, None, None],
        ["Start date", period.start_date.isoformat(), None, None],
        ["End date", period.end_date.isoformat(), None, None],
        ["Previous period", f"{period.previous_start_date.isoformat()} to {period.previous_end_date.isoformat()}", None, None],
        [None, None, None, None],
    ]
    kpis = [
        ("Total production shots", "total_production_shots"),
        ("Total OK shots", "total_ok_shots"),
        ("Total rejected shots", "total_rejected_shots"),
        ("Rejection percentage", "rejection_percentage"),
        ("Quality percentage", "quality_percentage"),
        ("Breakdown minutes", "breakdown_minutes"),
        ("Target achievement percentage", "target_achievement_percentage"),
        ("Machine availability percentage", "machine_availability_percentage"),
        ("Theoretical production pieces", "theoretical_production_pieces"),
    ]
    for label, key in kpis:
        current = summary.get(key)
        previous_value = previous.get(key)
        change = None
        if isinstance(current, (int, float)) and isinstance(previous_value, (int, float)):
            change = current - previous_value
        executive_rows.append([label, current, previous_value, change])
    completeness = summary.get("data_completeness", {})
    row_count = int(summary.get("production_rows") or 0)
    warnings = []
    for key, label in (
        ("rows_with_total_shots", "total shot measurements"),
        ("rows_with_ok_shots", "OK shot measurements"),
        ("rows_with_rejected_shots", "rejected shot measurements"),
    ):
        measured = int(completeness.get(key) or 0)
        if measured < row_count:
            warnings.append(f"{row_count - measured} production row(s) have no {label}.")
    if int(completeness.get("rows_with_cavity_count") or 0) < int(completeness.get("rows_with_total_shots") or 0):
        warnings.append("Theoretical pieces are unavailable for some rows because a positive cavity count is missing.")
    if summary.get("machine_availability_percentage") is None:
        warnings.append("Machine availability is unavailable because one or more selected shifts lack complete time or downtime inputs.")
    if summary.get("production_target_shots") is None:
        warnings.append("Target achievement is unavailable because a verified shot target is missing.")
    executive_rows.extend(
        [
            ["Data completeness warnings", ""],
            ["Rows with total shots", completeness.get("rows_with_total_shots")],
            ["Rows with OK shots", completeness.get("rows_with_ok_shots")],
            ["Rows with rejected shots", completeness.get("rows_with_rejected_shots")],
            ["Rows with verified cavity count", completeness.get("rows_with_cavity_count")],
            ["Warnings", ""],
            *([[warning, None, None, None] for warning in warnings] or [["No completeness warnings", None, None, None]]),
        ]
    )
    executive = _table_sheet(workbook, "Executive Summary", "Production Report Executive Summary", ["Metric", "Value", "Previous", "Change"], executive_rows)
    executive.column_dimensions["A"].width = 38
    executive.column_dimensions["B"].width = 24
    executive.column_dimensions["C"].width = 24
    executive.column_dimensions["D"].width = 20
    for row in range(10, 10 + len(kpis)):
        for column in (2, 3, 4):
            executive.cell(row, column).number_format = "#,##0.00"

    simple_sheets = [
        ("Production Summary", "Daily production summary", "daily", [
            ("period_start", "Production date"), ("total_production_shots", "Total shots"),
            ("total_ok_shots", "OK shots"), ("total_rejected_shots", "Rejected shots"),
            ("breakdown_minutes", "Breakdown minutes"),
        ]),
        ("Machine Performance", "Machine performance", "machine", [
            ("key", "Machine"), ("total_production_shots", "Total shots"),
            ("total_ok_shots", "OK shots"), ("total_rejected_shots", "Rejected shots"),
            ("production_target_shots", "Target shots"), ("target_achievement_percentage", "Target achievement %"),
        ]),
        ("Shift Performance", "Shift performance", "shift", [
            ("key", "Shift"), ("total_production_shots", "Total shots"),
            ("total_ok_shots", "OK shots"), ("total_rejected_shots", "Rejected shots"),
            ("production_target_shots", "Target shots"), ("target_achievement_percentage", "Target achievement %"),
        ]),
        ("Component Analysis", "Component analysis", "component", [
            ("key", "Component"), ("total_production_shots", "Total shots"),
            ("total_ok_shots", "OK shots"), ("total_rejected_shots", "Rejected shots"),
            ("production_target_shots", "Target shots"), ("target_achievement_percentage", "Target achievement %"),
        ]),
        ("Rejection Analysis", "Rejection category analysis", "rejection", [
            ("code", "Code"), ("description", "Description"),
            ("quantity_or_minutes", "Rejected quantity"), ("percentage", "Percent"),
            ("cumulative_percentage", "Cumulative percent"),
        ]),
        ("Breakdown Analysis", "Breakdown category analysis", "breakdown", [
            ("code", "Code"), ("description", "Description"),
            ("quantity_or_minutes", "Breakdown minutes"), ("percentage", "Percent"),
            ("cumulative_percentage", "Cumulative percent"),
        ]),
    ]
    for sheet_name, title, key, mapping in simple_sheets:
        items = data[key].get("items", [])
        _table_sheet(workbook, sheet_name, title, [label for _, label in mapping], _mapped_rows(items, mapping))

    target_items = data["machine"].get("items", [])
    target_mapping = [
        ("key", "Machine"), ("total_production_shots", "Actual shots"),
        ("production_target_shots", "Target shots"), ("target_achievement_percentage", "Achievement %"),
    ]
    target_sheet = _table_sheet(
        workbook, "Target vs Actual", "Target versus actual by machine",
        [label for _, label in target_mapping], _mapped_rows(target_items, target_mapping),
    )
    if target_items:
        target_sheet.conditional_formatting.add(
            f"D5:D{target_sheet.max_row}",
            CellIsRule(operator="lessThan", formula=["80"], fill=PatternFill("solid", fgColor="FCE4D6")),
        )

    trend_rows = []
    for key in ("daily", "monthly", "quarterly", "hourly"):
        for item in data[key].get("items", []):
            period_label = item.get("period_start") or (
                f"{item.get('production_date')} Shift {item.get('shift_number')} Hour {item.get('hour_number')}"
            )
            trend_rows.append(
                [key, period_label, item.get("total_production_shots"), item.get("total_ok_shots"),
                 item.get("total_rejected_shots"), item.get("breakdown_minutes")]
            )
    trend_sheet = _table_sheet(
        workbook, "Production Trends", "Production trends",
        ["Trend", "Period", "Total shots", "OK shots", "Rejected shots", "Breakdown minutes"], trend_rows,
    )

    detail_mapping = [
        ("production_id", "Production ID"), ("production_date", "Production date"), ("machine_id", "Machine"),
        ("shift_number", "Shift"), ("component_name", "Component"), ("cavity_count", "Cavities"),
        ("operator_name", "Operator"), ("record_type", "Record type"), ("hour_number", "Hour"),
        ("hour_start_datetime", "Hour start"), ("hour_end_datetime", "Hour end"), ("shot_counter", "Shot counter"),
        ("total_shots", "Total shots"), ("ok_shots", "OK shots"), ("rejected_shots", "Rejected shots"),
        ("type_of_rejection", "Rejection type"), ("rejection_code", "Rejection code"),
        ("type_of_breakdown", "Breakdown type"), ("breakdown_code", "Breakdown code"),
        ("breakdown_minutes", "Breakdown minutes"), ("field_status_json", "Field status JSON"),
    ]
    _table_sheet(
        workbook, "Detailed Production Data", "Detailed approved production data",
        [label for _, label in detail_mapping], _mapped_rows(data["details"], detail_mapping),
    )

    daily_rows = data["daily"].get("items", [])
    if daily_rows:
        chart = LineChart()
        chart.title = "Daily production shots"
        chart.y_axis.title = "Shots"
        chart.x_axis.title = "Production date"
        chart.add_data(Reference(trend_sheet, min_col=3, min_row=4, max_row=4 + len(daily_rows)), titles_from_data=True)
        chart.set_categories(Reference(trend_sheet, min_col=2, min_row=5, max_row=4 + len(daily_rows)))
        trend_sheet.add_chart(chart, "H4")
    if target_items:
        chart = BarChart()
        chart.title = "Machine target versus actual"
        chart.y_axis.title = "Shots"
        chart.x_axis.title = "Machine"
        chart.add_data(Reference(target_sheet, min_col=2, max_col=3, min_row=4, max_row=target_sheet.max_row), titles_from_data=True)
        chart.set_categories(Reference(target_sheet, min_col=1, min_row=5, max_row=target_sheet.max_row))
        target_sheet.add_chart(chart, "F4")

    workbook.properties.title = f"HPDC Production {period.label}"
    workbook.properties.subject = "Approved SQL Server production analytics"
    workbook.properties.creator = "HPDC Production AI Agent"
    try:
        file_descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(file_descriptor)
    except FileExistsError as exc:
        raise ReportAlreadyExistsError(f"A report already exists for {period.label}: {path.name}") from exc
    try:
        workbook.save(path)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    finally:
        workbook.close()
    return path
