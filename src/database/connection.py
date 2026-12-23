from __future__ import annotations

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session, sessionmaker

from src.config import Settings


def build_sql_server_url(settings: Settings) -> URL:
    """Build a SQL Server pyodbc URL without logging or exposing credentials."""
    if not settings.sql_server:
        raise ValueError("SQL_SERVER must be configured when SQL_ENABLED=true.")
    if not settings.sql_database:
        raise ValueError("SQL_DATABASE must be configured when SQL_ENABLED=true.")
    if not settings.sql_odbc_driver:
        raise ValueError("SQL_ODBC_DRIVER must name an installed Microsoft ODBC driver.")

    auth_mode = settings.sql_auth_mode
    if settings.sql_encrypt not in {"yes", "no"}:
        raise ValueError("SQL_ENCRYPT must be 'yes' or 'no'.")

    def odbc_value(value: str) -> str:
        return "{" + value.replace("}", "}}") + "}"

    if auth_mode == "windows":
        odbc_parts = [
            f"DRIVER={{{settings.sql_odbc_driver}}}",
            f"SERVER={odbc_value(settings.sql_server)}",
            f"DATABASE={odbc_value(settings.sql_database)}",
            "Trusted_Connection=yes",
            f"Encrypt={settings.sql_encrypt}",
            f"TrustServerCertificate={'yes' if settings.sql_trust_server_certificate else 'no'}",
        ]
    elif auth_mode == "sql":
        if not settings.sql_username or not settings.sql_password:
            raise ValueError("SQL_USERNAME and SQL_PASSWORD are required for SQL authentication.")
        odbc_parts = [
            f"DRIVER={{{settings.sql_odbc_driver}}}",
            f"SERVER={odbc_value(settings.sql_server)}",
            f"DATABASE={odbc_value(settings.sql_database)}",
            f"UID={odbc_value(settings.sql_username)}",
            f"PWD={odbc_value(settings.sql_password)}",
            f"Encrypt={settings.sql_encrypt}",
            f"TrustServerCertificate={'yes' if settings.sql_trust_server_certificate else 'no'}",
        ]
    else:
        raise ValueError("SQL_AUTH_MODE must be 'windows' or 'sql'.")

    return URL.create("mssql+pyodbc", query={"odbc_connect": ";".join(odbc_parts)})


def create_sql_server_engine(settings: Settings) -> Engine:
    url = build_sql_server_url(settings)
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=max(1, settings.sql_pool_size),
        max_overflow=max(0, settings.sql_max_overflow),
        fast_executemany=True,
        hide_parameters=True,
    )


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, class_=Session, expire_on_commit=False, autoflush=True)


def check_sql_server(engine: Engine) -> bool:
    with engine.connect() as connection:
        return connection.execute(text("SELECT 1")).scalar_one() == 1

