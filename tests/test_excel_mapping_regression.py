from __future__ import annotations

import shutil
from pathlib import Path

from openpyxl import load_workbook

from src.chart_generator import update_charts
from src.config import Settings
from src.excel_manager import ExcelManager
from src.production_analysis import calculate_production_summary, update_summary_sheet
from src.schemas import ProductionReport


BASELINE_HEADERS = [
    "Record ID",
    "Duplicate Check Key",
    "Record Status",
    "Source Image SHA-256",
    "Source Photo",
    "Confirmed At (UTC)",
    "Production Date",
    "Machine ID",
    "Component Name",
    "Number of Cavities",
    "Target",
    "Target Unit",
    "Operator Name",
    "Row Type",
    "Shift Number",
    "Shift Time Range",
    "Shift Heat No.",
    "Opt. Sign (Checked By)",
    "Shift I/C Sign (Verified By)",
    "Shift Remarks",
    "Hour Row (1-8)",
    "Production Period",
    "Shot Count",
    "Total Shot",
    "OK Shot",
    "Rej. Shot",
    "Type of Rej.",
    "Rejection Code",
    "Rejection Reason",
    "Produced Parts",
    "Rejection Details (JSON)",
    "Type of BD",
    "Breakdown Code",
    "Breakdown Reason",
    "BD/no. of min",
    "Hourly Remarks",
    "Report Remarks",
    "Other Entries (JSON)",
    "Field Status (JSON)",
    "Missing Fields (JSON)",
    "Demo Record",
]


def test_confirmed_record_preserves_excel_mapping_and_template(tmp_path: Path):
    """Generate a disposable baseline workbook and assert the legacy contract."""
    project_root = Path(__file__).resolve().parents[1]
    output_path = tmp_path / "Templates" / "production_sheet.xlsx"
    output_path.parent.mkdir()
    shutil.copy2(project_root / "Templates" / "production_sheet.template.xlsx", output_path)

    # Add controlled original-sheet content to verify it survives the save.
    workbook = load_workbook(output_path)
    workbook["Quality"]["A1"] = "=1+1"
    workbook["Quality"]["B1"] = "baseline value"
    workbook["Quality"]["B1"].number_format = "@"
    workbook.save(output_path)
    workbook.close()

    manager = ExcelManager(output_path, Settings(base_dir=tmp_path))
    report = ProductionReport.model_validate(
        {
            "production_date": "2026-11-16",
            "machine_id": "M-10",
            "component_name": "Synthetic Housing",
            "number_of_cavities": 2,
            "target": 1000,
            "target_unit": "shots",
            "operator_name": "Synthetic Operator",
            "shifts": [
                {
                    "shift_number": 2,
                    "heat_number": "HEAT-TEST-01",
                    "remarks": "Synthetic shift note",
                    "operator_signature": "Operator A",
                    "shift_ic_signature": "Supervisor B",
                }
            ],
            "records": [
                {
                    "record_type": "hourly",
                    "shift_number": 2,
                    "hour_number": 3,
                    "shot_counter": 12000,
                    "total_shots": 80,
                    "ok_shots": 77,
                    "rejected_shots": 3,
                    "produced_parts": 154,
                    "type_of_rejection": "Porosity",
                    "rejection_code": "P1",
                    "rejection_reason": "Synthetic rejection reason",
                    "rejection_details": [{"code": "P1", "description": "Porosity", "quantity": 3}],
                    "type_of_breakdown": "Die maintenance",
                    "breakdown_code": "B2",
                    "breakdown_reason": "Synthetic breakdown reason",
                    "breakdown_minutes": 5,
                    "remarks": "Synthetic hourly note",
                }
            ],
            "remarks": "Synthetic report note",
            "other_entries": ["Synthetic extra entry"],
        }
    )

    session = manager.begin_session()
    manager.append_report(session, report, "a" * 64, "synthetic-baseline.jpg")
    rows = manager.history_rows_from_sheet(manager._history(session.workbook))
    summary = calculate_production_summary(rows)
    update_summary_sheet(session.workbook, summary, manager.summary_sheet)
    update_charts(session.workbook, summary, manager.charts_sheet, manager.summary_sheet)
    manager.commit(session)
    session.workbook.close()

    result = load_workbook(output_path, data_only=False)
    assert result.sheetnames[:2] == ["Quality", "production_summary"]
    assert result["Quality"]["A1"].value == "=1+1"
    assert result["Quality"]["B1"].value == "baseline value"
    assert result["Quality"]["B1"].number_format == "@"

    history = result["Production Data"]
    assert [history.cell(1, col).value for col in range(1, 42)] == BASELINE_HEADERS
    assert history.tables["ProductionDataTable"].ref == "A1:AO2"
    assert history["G2"].value == "2026-11-16"
    assert history["H2"].value == "M-10"
    assert history["I2"].value == "Synthetic Housing"
    assert history["J2"].value == 2
    assert history["K2"].value == 1000
    assert history["M2"].value == "Synthetic Operator"
    assert history["N2"].value == "hourly"
    assert history["O2"].value == 2
    assert history["P2"].value == "03:00 PM to 11:00 PM"
    assert history["Q2"].value == "HEAT-TEST-01"
    assert history["R2"].value == "Operator A"
    assert history["S2"].value == "Supervisor B"
    assert history["T2"].value == "Synthetic shift note"
    assert history["U2"].value == 3
    assert history["W2"].value == 12000
    assert history["X2"].value == 80
    assert history["Y2"].value == 77
    assert history["Z2"].value == 3
    assert history["AA2"].value == "Porosity"
    assert history["AB2"].value == "P1"
    assert history["AC2"].value == "Synthetic rejection reason"
    assert history["AD2"].value == 154
    assert history["AF2"].value == "Die maintenance"
    assert history["AG2"].value == "B2"
    assert history["AH2"].value == "Synthetic breakdown reason"
    assert history["AI2"].value == 5
    assert history["AJ2"].value == "Synthetic hourly note"
    assert history["AK2"].value == "Synthetic report note"
    assert history["AL2"].value == '["Synthetic extra entry"]'
    assert history["AO2"].value is False

    assert "Production Summary" in result.sheetnames
    assert "Charts" in result.sheetnames
    assert "Production Audit" in result.sheetnames
    assert len(result["Charts"]._charts) == 5
    result.close()


def test_shift_specific_values_use_existing_excel_columns_without_cross_shift_copy(tmp_path: Path):
    project_root = Path(__file__).resolve().parents[1]
    output_path = tmp_path / "Templates" / "production_sheet.xlsx"
    output_path.parent.mkdir()
    shutil.copy2(project_root / "Templates" / "production_sheet.template.xlsx", output_path)
    manager = ExcelManager(output_path, Settings(base_dir=tmp_path))
    report = ProductionReport.model_validate(
        {
            "production_date": "2026-11-16",
            "machine_id": "M-10",
            "shifts": [
                {
                    "shift_number": 1,
                    "component_name": "Shift One Part",
                    "number_of_cavities": 2,
                    "target": 100,
                    "target_unit": "shots",
                    "operator_name": "Operator One",
                },
                {
                    "shift_number": 2,
                    "component_name": "Shift Two Part",
                    "number_of_cavities": 4,
                    "target": 200,
                    "target_unit": "shots",
                    "operator_name": "Operator Two",
                },
            ],
            "records": [
                {"record_type": "hourly", "shift_number": 1, "hour_number": 1, "total_shots": 10, "ok_shots": 9, "rejected_shots": 1},
                {"record_type": "hourly", "shift_number": 2, "hour_number": 1, "total_shots": 20, "ok_shots": 19, "rejected_shots": 1},
            ],
        }
    )

    session = manager.begin_session()
    manager.append_report(session, report, "c" * 64, "two-shift-synthetic.png")
    rows = manager.history_rows_from_sheet(manager._history(session.workbook))
    summary = calculate_production_summary(rows)
    update_summary_sheet(session.workbook, summary, manager.summary_sheet)
    update_charts(session.workbook, summary, manager.charts_sheet, manager.summary_sheet)
    manager.commit(session)
    session.workbook.close()

    result = load_workbook(output_path, data_only=False)
    history = result["Production Data"]
    assert [history.cell(row, 9).value for row in (2, 3)] == ["Shift One Part", "Shift Two Part"]
    assert [history.cell(row, 10).value for row in (2, 3)] == [2, 4]
    assert [history.cell(row, 11).value for row in (2, 3)] == [100, 200]
    assert [history.cell(row, 13).value for row in (2, 3)] == ["Operator One", "Operator Two"]
    result.close()
