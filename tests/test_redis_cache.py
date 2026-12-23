from __future__ import annotations

from pathlib import Path

import redis
from fastapi.testclient import TestClient

from src.backend.main import create_app
from src.config import Settings
from src.database.redis_cache import EXTRACTION_SCHEMA_VERSION, RedisExtractionCache
from src.schemas import ProductionReport
from src.vision_agent import EXTRACTION_PROMPT_VERSION


def synthetic_report() -> ProductionReport:
    return ProductionReport.model_validate(
        {
            "production_date": "2026-11-16",
            "machine_id": "M-CACHE",
            "records": [],
        }
    )


class MemoryRedis:
    def __init__(self):
        self.data = {}
        self.ttl = {}
        self.fail = False

    def get(self, key):
        if self.fail:
            raise redis.exceptions.ConnectionError("synthetic redis offline")
        return self.data.get(key)

    def setex(self, key, ttl, value):
        if self.fail:
            raise redis.exceptions.ConnectionError("synthetic redis offline")
        self.data[key] = value
        self.ttl[key] = ttl

    def delete(self, key):
        self.data.pop(key, None)


def image_bytes() -> bytes:
    from io import BytesIO
    from PIL import Image

    stream = BytesIO()
    Image.new("RGB", (20, 20), "white").save(stream, format="PNG")
    return stream.getvalue()


def test_redis_key_scopes_image_model_prompt_schema_and_user():
    cache = RedisExtractionCache(MemoryRedis(), 120, "scope-123")
    key = cache.cache_key("a" * 64, "gemini-test")

    assert "a" * 64 in key
    assert "gemini-test" not in key
    assert EXTRACTION_PROMPT_VERSION in key
    assert EXTRACTION_SCHEMA_VERSION in key
    assert key.endswith("scope-123")


def test_cache_stores_valid_report_json_with_configured_ttl_only():
    redis_client = MemoryRedis()
    cache = RedisExtractionCache(redis_client, 300, "scope")
    cache.set_report("b" * 64, "model-v1", synthetic_report())
    key = cache.cache_key("b" * 64, "model-v1")

    assert redis_client.ttl[key] == 300
    assert isinstance(redis_client.data[key], str)
    assert cache.get_report("b" * 64, "model-v1").machine_id == "M-CACHE"


def test_invalid_cached_json_is_deleted_and_treated_as_miss():
    redis_client = MemoryRedis()
    cache = RedisExtractionCache(redis_client, 300, "scope")
    key = cache.cache_key("c" * 64, "model-v1")
    redis_client.data[key] = '{"records":"not-a-list"}'

    assert cache.get_report("c" * 64, "model-v1") is None
    assert key not in redis_client.data


def test_cache_unavailable_does_not_stop_extraction_cache_reads_or_writes():
    redis_client = MemoryRedis()
    cache = RedisExtractionCache(redis_client, 300, "scope")
    redis_client.fail = True

    assert cache.get_report("d" * 64, "model-v1") is None
    assert cache.set_report("d" * 64, "model-v1", synthetic_report()) is False


def test_api_uses_cache_then_force_refresh_calls_extractor_again(tmp_path: Path):
    settings = Settings(base_dir=tmp_path, api_key="cache-test-key", gemini_api_key="mock")
    cache = RedisExtractionCache(MemoryRedis(), 300, "test-scope")
    calls = []

    def fake_extract(_image, _mime_type, _settings):
        calls.append(1)
        return synthetic_report()

    client = TestClient(
        create_app(
            settings=settings,
            manager_factory=lambda: None,
            extractor=fake_extract,
            extraction_cache=cache,
        )
    )
    image = image_bytes()
    headers = {"X-API-Key": "cache-test-key"}
    first = client.post("/api/v1/extract", headers=headers, files={"file": ("sheet.png", image, "image/png")})
    second = client.post("/api/v1/extract", headers=headers, files={"file": ("sheet.png", image, "image/png")})
    refreshed = client.post(
        "/api/v1/extract",
        headers=headers,
        data={"force_refresh": "true"},
        files={"file": ("sheet.png", image, "image/png")},
    )

    assert first.status_code == second.status_code == refreshed.status_code == 200
    assert first.json()["cached"] is False
    assert second.json()["source"] == "redis"
    assert second.json()["cached"] is True
    assert refreshed.json()["source"] == "gemini"
    assert refreshed.json()["cached"] is False
    assert len(calls) == 2
    metrics = refreshed.json()["data"]["metrics"]
    assert metrics["redis_cache_hits"] == 1
    assert metrics["redis_cache_misses"] == 1
    assert metrics["gemini_api_calls"] == 2


def test_invalid_extraction_response_is_not_cached(tmp_path: Path):
    settings = Settings(base_dir=tmp_path, api_key="cache-test-key", gemini_api_key="mock")
    redis_client = MemoryRedis()
    cache = RedisExtractionCache(redis_client, 300, "test-scope")

    def invalid_extract(_image, _mime_type, _settings):
        return {"records": "not-a-list"}

    client = TestClient(
        create_app(settings=settings, extractor=invalid_extract, extraction_cache=cache)
    )
    response = client.post(
        "/api/v1/extract",
        headers={"X-API-Key": "cache-test-key"},
        files={"file": ("bad.png", image_bytes(), "image/png")},
    )

    assert response.status_code == 502
    assert redis_client.data == {}

