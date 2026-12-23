from __future__ import annotations

import pytest
from sqlalchemy.dialects import mssql
from sqlalchemy.schema import CreateTable

from src.config import Settings
from src.database.connection import build_sql_server_url
from src.database.export_schema import render_indexes, render_tables
from src.database.models import Base


EXPECTED_TABLES = {
    "MachineMaster",
    "ProductionHeader",
    "ShiftProduction",
    "HourlyProduction",
    "RejectionMaster",
    "RejectionDetails",
    "BreakdownMaster",
    "BreakdownDetails",
    "ExtractionLogs",
    "ValidationErrors",
    "ReportHistory",
    "EmailLogs",
    "SchedulerLogs",
}


def test_normalized_schema_has_expected_sql_server_tables_and_foreign_keys():
    assert set(Base.metadata.tables) == EXPECTED_TABLES
    assert any(
        str(index.name) == "UX_HourlyProduction_RecordKey_Active" and index.unique
        for index in Base.metadata.tables["HourlyProduction"].indexes
    )
    assert any(
        constraint.name == "UQ_ProductionHeader_ImageHash"
        for constraint in Base.metadata.tables["ProductionHeader"].constraints
    )
    assert any(
        foreign_key.target_fullname == "MachineMaster.MachineID"
        for foreign_key in Base.metadata.tables["ProductionHeader"].foreign_keys
    )


def test_table_ddl_compiles_for_microsoft_sql_server():
    dialect = mssql.dialect()
    sql = "\n".join(str(CreateTable(table).compile(dialect=dialect)) for table in Base.metadata.sorted_tables)

    assert "IDENTITY" in sql
    assert "DATETIMEOFFSET" in sql
    assert "[ProductionDate] DATE NOT NULL" in sql
    assert "NVARCHAR" in sql
    assert "NVARCHAR(max)" in sql
    assert "NTEXT" not in sql
    assert "CREATE TABLE [ProductionHeader]" in sql
    assert "DROP TABLE" not in sql.upper()


def test_schema_scripts_are_additive_and_include_filtered_duplicate_index():
    tables = render_tables()
    indexes = render_indexes()
    assert "IF OBJECT_ID" in tables
    assert "IF NOT EXISTS" in indexes
    assert "WHERE RecordStatus = 'Active'" in indexes
    assert "DROP TABLE" not in tables.upper()
    assert "TRUNCATE TABLE" not in tables.upper()


def test_windows_auth_connection_url_uses_sql_server_odbc_driver():
    settings = Settings(
        sql_server=r"localhost\SQLEXPRESS",
        sql_database="ProductionAnalyticsDB",
        sql_auth_mode="windows",
    )
    url = build_sql_server_url(settings)
    connect_string = url.query["odbc_connect"]

    assert url.drivername == "mssql+pyodbc"
    assert "Trusted_Connection=yes" in connect_string
    assert "DRIVER={ODBC Driver 18 for SQL Server}" in connect_string
    assert "DATABASE={ProductionAnalyticsDB}" in connect_string


def test_sql_auth_connection_string_escapes_password_and_rejects_missing_credentials():
    settings = Settings(
        sql_server="localhost",
        sql_database="ProductionAnalyticsDB",
        sql_auth_mode="sql",
        sql_username="test-user",
        sql_password="p;ass}",
    )
    connect_string = build_sql_server_url(settings).query["odbc_connect"]
    assert "UID={test-user}" in connect_string
    assert "PWD={p;ass}}}" in connect_string

    with pytest.raises(ValueError, match="SQL_USERNAME and SQL_PASSWORD"):
        build_sql_server_url(Settings(sql_server="localhost", sql_auth_mode="sql"))


def test_sql_server_and_database_are_required_when_building_connection():
    with pytest.raises(ValueError, match="SQL_SERVER"):
        build_sql_server_url(Settings(sql_server=""))

