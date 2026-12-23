from __future__ import annotations

from io import BytesIO
from pathlib import Path
from shutil import copy2

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from PIL import Image

from src.backend.main import create_app
from src.config import Settings
from src.database.repository import DatabaseSaveResult
from src.excel_manager import ExcelManager
from src.schemas import ProductionReport


def image_bytes(format_name: str = "PNG") -> bytes:
    stream = BytesIO()
    Image.new("RGB", (40, 20), "white").save(stream, format=format_name)
    return stream.getvalue()


def valid_report() -> dict:
    return {
        "production_date": "2026-11-16",
        "machine_id": "M-TEST",
        "component_name": "Synthetic Component",
        "number_of_cavities": 2,
        "target": 100,
        "target_unit": "shots",
        "operator_name": "Synthetic Operator",
        "shifts": [{"shift_number": 1, "heat_number": "HEAT-TEST"}],
        "records": [
            {
                "record_type": "hourly",
                "shift_number": 1,
                "hour_number": 1,
                "shot_counter": 100,
                "total_shots": 10,
                "ok_shots": 9,
                "rejected_shots": 1,
                "breakdown_minutes": 0,
            }
        ],
    }


def make_client(
    tmp_path: Path,
    workbook_path: Path | None = None,
    database_repository_factory=None,
) -> TestClient:
    settings = Settings(base_dir=tmp_path, api_key="test-api-key", gemini_api_key="mock-key")

    def fake_extract(_image: bytes, _mime_type: str, _settings: Settings) -> ProductionReport:
        return ProductionReport.model_validate(valid_report())

    def manager_factory():
        if workbook_path is None:
            raise AssertionError("The manager should only be constructed for confirmation.")
        return ExcelManager(workbook_path, settings)

    return TestClient(
        create_app(
            settings=settings,
            manager_factory=manager_factory,
            extractor=fake_extract,
            database_repository_factory=database_repository_factory,
        )
    )


def test_health_and_request_id_are_available_without_api_key(tmp_path: Path):
    client = make_client(tmp_path)
    response = client.get("/health", headers={"X-Request-ID": "baseline-check-01"})

    assert response.status_code == 200
    assert response.json()["data"]["status"] == "ok"
    assert response.json()["request_id"] == "baseline-check-01"
    assert response.headers["X-Request-ID"] == "baseline-check-01"


def test_extraction_requires_api_key_and_returns_structured_data(tmp_path: Path):
    client = make_client(tmp_path)
    image = image_bytes()
    denied = client.post("/api/v1/extract", files={"file": ("sheet.png", image, "image/png")})
    assert denied.status_code == 401
    assert denied.json()["error"]["code"] == "unauthorized"

    response = client.post(
        "/api/v1/extract",
        headers={"X-API-Key": "test-api-key"},
        data={"rotation_degrees": "0"},
        files={"file": ("sheet.png", image, "image/png")},
    )
    body = response.json()
    assert response.status_code == 200
    assert body["success"] is True
    assert body["source"] == "gemini"
    assert body["cached"] is False
    assert body["processing_time_seconds"] >= 0
    assert body["data"]["report"]["machine_id"] == "M-TEST"
    assert len(body["data"]["image_hash"]) == 64


def test_batch_extract_accepts_webp_and_reports_each_file(tmp_path: Path):
    client = make_client(tmp_path)
    files = [
        ("files", ("one.png", image_bytes("PNG"), "image/png")),
        ("files", ("two.webp", image_bytes("WEBP"), "image/webp")),
    ]
    response = client.post(
        "/api/v1/extract/batch",
        headers={"X-API-Key": "test-api-key"},
        files=files,
        data={"rotation_degrees": "0"},
    )

    assert response.status_code == 200
    result = response.json()["data"]
    assert result["success_count"] == 2
    assert [item["filename"] for item in result["results"]] == ["one.png", "two.webp"]


def test_invalid_file_type_and_report_validation_have_safe_errors(tmp_path: Path):
    client = make_client(tmp_path)
    headers = {"X-API-Key": "test-api-key"}
    invalid_image = client.post(
        "/api/v1/extract",
        headers=headers,
        files={"file": ("notes.txt", b"not an image", "text/plain")},
    )
    assert invalid_image.status_code == 415
    assert invalid_image.json()["error"]["code"] == "unsupported_file_type"

    invalid_report = client.post("/api/v1/validate", headers=headers, json={"records": "bad"})
    assert invalid_report.status_code == 422
    assert invalid_report.json()["error"]["code"] == "invalid_request"

    valid = client.post("/api/v1/validate", headers=headers, json=valid_report())
    assert valid.status_code == 200
    assert valid.json()["data"]["machine_id"] == "M-TEST"


def test_confirmation_uses_existing_excel_workflow_in_temp_copy(tmp_path: Path):
    workbook_path = tmp_path / "production_sheet.xlsx"
    copy2(Path(__file__).resolve().parents[1] / "Templates" / "production_sheet.template.xlsx", workbook_path)
    client = make_client(tmp_path, workbook_path)
    response = client.post(
        "/api/v1/confirm",
        headers={"X-API-Key": "test-api-key"},
        json={
            "report": valid_report(),
            "image_hash": "b" * 64,
            "filename": "synthetic-confirmation.png",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["data"]["saved"] is True
    assert body["data"]["records_added"] == 1
    saved = load_workbook(workbook_path, data_only=False)
    assert saved["Production Data"]["H2"].value == "M-TEST"
    assert saved["Production Data"]["X2"].value == 10
    assert "Quality" in saved.sheetnames
    saved.close()


def test_sql_confirm_sync_is_idempotent_across_excel_retry(tmp_path: Path):
    workbook_path = tmp_path / "production_sheet.xlsx"
    copy2(Path(__file__).resolve().parents[1] / "Templates" / "production_sheet.template.xlsx", workbook_path)

    class FakeRepository:
        result = None
        marks = []

        def find_by_image_hash(self, _report, _image_hash, _filename):
            return self.result

        def save_confirmed_report(self, _report, _image_hash, _filename, _allow_correction):
            self.result = DatabaseSaveResult(91, True, "Pending", 0, 1)
            return self.result

        def mark_excel_synced(self, production_id, record_count):
            self.marks.append((production_id, record_count))
            self.result = DatabaseSaveResult(production_id, False, "Completed", record_count, 1)

        def mark_excel_failed(self, _production_id):
            raise AssertionError("The successful synthetic Excel save should not be marked failed.")

    repository = FakeRepository()
    client = make_client(tmp_path, workbook_path, database_repository_factory=lambda: repository)
    request_body = {
        "report": valid_report(),
        "image_hash": "f" * 64,
        "filename": "synthetic-confirmation.png",
    }
    headers = {"X-API-Key": "test-api-key"}
    first = client.post("/api/v1/confirm", headers=headers, json=request_body)
    second = client.post("/api/v1/confirm", headers=headers, json=request_body)

    assert first.status_code == 200
    assert first.json()["data"]["production_id"] == 91
    assert first.json()["data"]["saved"] is True
    assert second.status_code == 200
    assert second.json()["data"]["already_confirmed"] is True
    assert repository.marks == [(91, 1)]
