from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import load_dotenv
import yaml


BASE_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    base_dir: Path = BASE_DIR
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip()
    save_uploads: bool = os.getenv("SAVE_UPLOADS", "false").strip().lower() in {"1", "true", "yes"}
    api_base_url: str = os.getenv("API_BASE_URL", "http://127.0.0.1:8000").strip().rstrip("/")
    api_key: str = os.getenv("API_KEY", "").strip()
    api_timeout_seconds: float = float(os.getenv("API_TIMEOUT_SECONDS", "90"))
    sql_enabled: bool = os.getenv("SQL_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    sql_server: str = os.getenv("SQL_SERVER", "").strip()
    sql_database: str = os.getenv("SQL_DATABASE", "ProductionAnalyticsDB").strip()
    sql_auth_mode: str = os.getenv("SQL_AUTH_MODE", "windows").strip().lower()
    sql_username: str = os.getenv("SQL_USERNAME", "").strip()
    sql_password: str = os.getenv("SQL_PASSWORD", "")
    sql_odbc_driver: str = os.getenv("SQL_ODBC_DRIVER", "ODBC Driver 18 for SQL Server").strip()
    sql_encrypt: str = os.getenv("SQL_ENCRYPT", "yes").strip().lower()
    sql_trust_server_certificate: bool = os.getenv("SQL_TRUST_SERVER_CERTIFICATE", "no").strip().lower() in {"1", "true", "yes"}
    sql_pool_size: int = int(os.getenv("SQL_POOL_SIZE", "5"))
    sql_max_overflow: int = int(os.getenv("SQL_MAX_OVERFLOW", "10"))
    redis_enabled: bool = os.getenv("REDIS_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    redis_url: str = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0").strip()
    redis_ttl_seconds: int = int(os.getenv("REDIS_TTL_SECONDS", "86400"))
    smtp_host: str = os.getenv("SMTP_HOST", "").strip()
    smtp_port: int = int(os.getenv("SMTP_PORT", "587"))
    smtp_username: str = os.getenv("SMTP_USERNAME", "").strip()
    smtp_password: str = os.getenv("SMTP_PASSWORD", "")
    email_from: str = os.getenv("EMAIL_FROM", "").strip()
    email_to: str = os.getenv("EMAIL_TO", "").strip()
    email_cc: str = os.getenv("EMAIL_CC", "").strip()
    email_bcc: str = os.getenv("EMAIL_BCC", "").strip()
    email_enabled: bool = os.getenv("EMAIL_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    email_dry_run: bool = os.getenv("EMAIL_DRY_RUN", "true").strip().lower() in {"1", "true", "yes"}
    scheduler_enabled: bool = os.getenv("SCHEDULER_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    timezone_name: str = os.getenv("TIMEZONE", "Asia/Kolkata").strip()
    smtp_timeout_seconds: float = float(os.getenv("SMTP_TIMEOUT_SECONDS", "20"))
    email_retry_attempts: int = int(os.getenv("EMAIL_RETRY_ATTEMPTS", "3"))

    @property
    def templates_dir(self) -> Path:
        return self.base_dir / "Templates"

    @property
    def output_dir(self) -> Path:
        return self.base_dir / "Output"

    @property
    def uploads_dir(self) -> Path:
        return self.base_dir / "data_uploads"

    @property
    def mapping_path(self) -> Path:
        return self.base_dir / "config" / "excel_mapping.yaml"


def load_mapping(path: Path | None = None) -> dict:
    mapping_path = path or Settings().mapping_path
    if not mapping_path.exists():
        return {}
    with mapping_path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def discover_workbook(mapping: dict | None = None, base_dir: Path | None = None) -> Path:
    """Resolve the configured workbook, or the only supported template."""
    mapping = mapping if mapping is not None else load_mapping()
    root = Path(base_dir or BASE_DIR)
    configured = mapping.get("workbook")
    if configured:
        path = (root / configured).resolve()
        if path.is_file():
            return path

    candidates = sorted(
        p for p in (root / "Templates").glob("*")
        if p.suffix.lower() in {".xlsx", ".xlsm"} and not p.name.startswith("~$")
    )
    if not candidates:
        if configured:
            raise FileNotFoundError(f"Configured workbook was not found and no .xlsx or .xlsm workbook is available in Templates: {root / 'Templates'}")
        raise FileNotFoundError("No .xlsx or .xlsm workbook was found in Templates.")
    if len(candidates) > 1:
        raise RuntimeError("More than one Excel workbook is in Templates and the configured path is missing. Select one in config/excel_mapping.yaml.")
    return candidates[0]
