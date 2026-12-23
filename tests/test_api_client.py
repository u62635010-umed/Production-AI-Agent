from __future__ import annotations

from src.api_client import ProductionAPIClient


class FakeResponse:
    status_code = 200
    is_success = True

    def json(self):
        return {"success": True, "data": {"total_production_shots": 42}}


def test_analytics_client_uses_authenticated_get_and_returns_data(monkeypatch):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return FakeResponse()

    monkeypatch.setattr("src.api_client.httpx.request", fake_request)
    client = ProductionAPIClient("http://127.0.0.1:8000", "secret", 10)

    result = client.analytics(
        "summary",
        {"start_date": "2026-01-01", "machine_id": "M-1"},
    )

    assert result["total_production_shots"] == 42
    assert calls[0][0] == "GET"
    assert calls[0][1] == "http://127.0.0.1:8000/api/v1/analytics/summary"
    assert calls[0][2]["params"]["machine_id"] == "M-1"
    assert calls[0][2]["headers"]["X-API-Key"] == "secret"


def test_analytics_client_rejects_unknown_route_before_request(monkeypatch):
    calls = []
    monkeypatch.setattr("src.api_client.httpx.request", lambda *args, **kwargs: calls.append(args))
    client = ProductionAPIClient("http://127.0.0.1:8000", "secret")

    try:
        client.analytics("../confirm")
    except ValueError as exc:
        assert "Unsupported" in str(exc)
    else:
        raise AssertionError("Unknown routes should be rejected.")

    assert not calls


def test_report_generation_client_uses_authenticated_period_route(monkeypatch):
    calls = []
    monkeypatch.setattr(
        "src.api_client.httpx.request",
        lambda method, url, **kwargs: (calls.append((method, url, kwargs)) or FakeResponse()),
    )
    client = ProductionAPIClient("http://127.0.0.1:8000", "secret")

    result = client.generate_report("quarterly", {"year": 2026, "quarter": 1})

    assert result["total_production_shots"] == 42
    assert calls[0][0] == "POST"
    assert calls[0][1] == "http://127.0.0.1:8000/api/v1/reports/quarterly"
    assert calls[0][2]["params"] == {"year": 2026, "quarter": 1}
