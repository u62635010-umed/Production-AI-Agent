from __future__ import annotations

from dataclasses import dataclass

import httpx

from src.config import Settings


class APIConnectionError(RuntimeError):
    """The backend could not be reached; callers may use local services."""


class APIResponseError(RuntimeError):
    """The backend returned an HTTP or structured application error."""

    def __init__(self, status_code: int, message: str):
        self.status_code = status_code
        super().__init__(message)


@dataclass(frozen=True)
class ProductionAPIClient:
    base_url: str
    api_key: str
    timeout_seconds: float = 90

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> "ProductionAPIClient":
        settings = settings or Settings()
        return cls(settings.api_base_url, settings.api_key, settings.api_timeout_seconds)

    def _request(self, method: str, path: str, **kwargs) -> dict:
        headers = dict(kwargs.pop("headers", {}))
        headers["X-API-Key"] = self.api_key
        try:
            response = httpx.request(
                method,
                f"{self.base_url}{path}",
                headers=headers,
                timeout=self.timeout_seconds,
                **kwargs,
            )
        except httpx.HTTPError as exc:
            raise APIConnectionError("The production API could not be reached.") from exc

        try:
            payload = response.json()
        except ValueError as exc:
            raise APIResponseError(response.status_code, "The production API returned an invalid response.") from exc
        if not response.is_success or not payload.get("success", False):
            error = payload.get("error") or {}
            raise APIResponseError(response.status_code, error.get("message", "The production API request failed."))
        return payload

    def extract(
        self,
        image_bytes: bytes,
        filename: str,
        rotation_degrees: int = 0,
        force_refresh: bool = False,
    ) -> dict:
        response = self._request(
            "POST",
            "/api/v1/extract",
            data={"rotation_degrees": str(rotation_degrees), "force_refresh": str(force_refresh).lower()},
            files={"file": (filename, image_bytes, "application/octet-stream")},
        )
        return response["data"]["report"]

    def extract_batch(
        self,
        images: list[tuple[str, bytes]],
        rotation_degrees: int = 0,
        force_refresh: bool = False,
    ) -> dict:
        response = self._request(
            "POST",
            "/api/v1/extract/batch",
            data={"rotation_degrees": str(rotation_degrees), "force_refresh": str(force_refresh).lower()},
            files=[("files", (filename, content, "application/octet-stream")) for filename, content in images],
        )
        return response["data"]

    def validate(self, report: dict) -> dict:
        response = self._request("POST", "/api/v1/validate", json=report)
        return response["data"]

    def confirm(self, report: dict, image_hash: str, filename: str, allow_correction: bool = False) -> dict:
        response = self._request(
            "POST",
            "/api/v1/confirm",
            json={
                "report": report,
                "image_hash": image_hash,
                "filename": filename,
                "allow_correction": allow_correction,
            },
        )
        return response["data"]

    def analytics(self, route: str, params: dict | None = None) -> dict:
        supported_routes = {
            "summary", "machine", "shift", "component", "rejection", "breakdown",
            "hourly", "daily", "monthly", "quarterly", "periods", "metrics",
        }
        if route not in supported_routes:
            raise ValueError("Unsupported production analytics route.")
        response = self._request(
            "GET",
            f"/api/v1/analytics/{route}",
            params=params or {},
        )
        return response["data"]

    def production_history(self, params: dict | None = None) -> dict:
        response = self._request("GET", "/api/v1/production", params=params or {})
        return response["data"]

    def production_detail(self, production_id: int) -> dict:
        response = self._request("GET", f"/api/v1/production/{int(production_id)}")
        return response["data"]

    def generate_report(self, report_type: str, params: dict | None = None) -> dict:
        if report_type not in {"monthly", "quarterly"}:
            raise ValueError("Only monthly and quarterly consolidated reports are supported.")
        response = self._request("POST", f"/api/v1/reports/{report_type}", params=params or {})
        return response["data"]

    def report_history(self, limit: int = 100, offset: int = 0) -> dict:
        response = self._request(
            "GET", "/api/v1/reports/history", params={"limit": limit, "offset": offset}
        )
        return response["data"]

    def download_report(self, report_id: int) -> bytes:
        try:
            response = httpx.get(
                f"{self.base_url}/api/v1/reports/download/{int(report_id)}",
                headers={"X-API-Key": self.api_key},
                timeout=self.timeout_seconds,
            )
        except httpx.HTTPError as exc:
            raise APIConnectionError("The production API could not be reached.") from exc
        if not response.is_success:
            try:
                payload = response.json()
            except ValueError:
                payload = {}
            error = payload.get("error") or {}
            raise APIResponseError(response.status_code, error.get("message", "The report download failed."))
        return response.content

