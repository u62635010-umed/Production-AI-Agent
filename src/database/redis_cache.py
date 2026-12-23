from __future__ import annotations

import hashlib
import logging
from threading import Lock
import time

import redis
from pydantic import ValidationError

from src.config import Settings
from src.schemas import ProductionReport
from src.vision_agent import EXTRACTION_PROMPT_VERSION


logger = logging.getLogger("production_ai_agent.redis")
EXTRACTION_SCHEMA_VERSION = "production-report-v2"


class ExtractionMetrics:
    def __init__(self):
        self._lock = Lock()
        self._cache_hits = 0
        self._cache_misses = 0
        self._gemini_api_calls = 0
        self._processing_samples = 0
        self._processing_seconds_total = 0.0

    def cache_hit(self) -> None:
        with self._lock:
            self._cache_hits += 1

    def cache_miss(self) -> None:
        with self._lock:
            self._cache_misses += 1

    def gemini_call(self) -> None:
        with self._lock:
            self._gemini_api_calls += 1

    def processing_time(self, elapsed: float) -> None:
        with self._lock:
            self._processing_samples += 1
            self._processing_seconds_total += max(0.0, elapsed)

    def snapshot(self) -> dict:
        with self._lock:
            total = self._cache_hits + self._cache_misses
            return {
                "total_image_requests": self._processing_samples,
                "redis_cache_hits": self._cache_hits,
                "redis_cache_misses": self._cache_misses,
                "redis_cache_hit_rate": (self._cache_hits / total) if total else 0.0,
                "gemini_api_calls": self._gemini_api_calls,
                "average_processing_time_seconds": (
                    self._processing_seconds_total / self._processing_samples
                    if self._processing_samples
                    else 0.0
                ),
            }


class RedisExtractionCache:
    """Optional cache for validated report JSON; never stores image bytes."""

    def __init__(self, client, ttl_seconds: int, user_scope: str):
        self.client = client
        self.ttl_seconds = max(1, int(ttl_seconds))
        self.user_scope = user_scope

    @classmethod
    def from_settings(cls, settings: Settings) -> "RedisExtractionCache":
        if not settings.redis_url:
            raise ValueError("REDIS_URL must be set when REDIS_ENABLED=true.")
        if settings.redis_ttl_seconds <= 0:
            raise ValueError("REDIS_TTL_SECONDS must be a positive number.")
        client = redis.Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=1.5,
            socket_timeout=2.0,
            health_check_interval=30,
        )
        user_scope = hashlib.sha256(settings.api_key.encode("utf-8")).hexdigest()[:16] if settings.api_key else "anonymous"
        return cls(client=client, ttl_seconds=settings.redis_ttl_seconds, user_scope=user_scope)

    def cache_key(self, image_hash: str, model_version: str) -> str:
        model_scope = hashlib.sha256(model_version.encode("utf-8")).hexdigest()[:16]
        return (
            f"hpdc:extraction:v1:{image_hash}:{model_scope}:"
            f"{EXTRACTION_PROMPT_VERSION}:{EXTRACTION_SCHEMA_VERSION}:{self.user_scope}"
        )

    def get_report(self, image_hash: str, model_version: str) -> ProductionReport | None:
        key = self.cache_key(image_hash, model_version)
        try:
            cached_json = self.client.get(key)
        except redis.exceptions.RedisError as exc:
            logger.warning("Redis lookup unavailable error_type=%s", type(exc).__name__)
            return None
        if cached_json is None:
            return None
        try:
            return ProductionReport.model_validate_json(cached_json)
        except (ValidationError, TypeError, ValueError) as exc:
            logger.warning("Invalid Redis extraction removed error_type=%s", type(exc).__name__)
            try:
                self.client.delete(key)
            except redis.exceptions.RedisError:
                pass
            return None

    def set_report(self, image_hash: str, model_version: str, report: ProductionReport) -> bool:
        key = self.cache_key(image_hash, model_version)
        try:
            self.client.setex(key, self.ttl_seconds, report.model_dump_json())
            return True
        except redis.exceptions.RedisError as exc:
            logger.warning("Redis write unavailable error_type=%s", type(exc).__name__)
            return False

