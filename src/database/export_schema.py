"""Export additive, SQL Server-compatible CREATE scripts from ORM metadata."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy.dialects import mssql
from sqlalchemy.schema import CreateIndex, CreateTable

from src.database.models import Base


SQL_DIR = Path(__file__).resolve().parent / "sql"


def render_tables() -> str:
    chunks = [
        "-- Additive SQL Server schema generated from src.database.models.",
        "-- Existing tables are left unchanged. Review schema drift before upgrading an existing database.",
        "SET XACT_ABORT ON;",
        "GO",
    ]
    dialect = mssql.dialect()
    for table in Base.metadata.sorted_tables:
        create_statement = "\n".join(
            line.expandtabs(4).rstrip() for line in str(CreateTable(table).compile(dialect=dialect)).strip().splitlines()
        )
        chunks.extend(
            [
                f"IF OBJECT_ID(N'dbo.{table.name}', N'U') IS NULL",
                "BEGIN",
                f"    {create_statement.replace(chr(10), chr(10) + '    ')};",
                "END;",
                "GO",
            ]
        )
    return "\n".join(chunks) + "\n"


def render_indexes() -> str:
    chunks = [
        "-- Additive SQL Server indexes generated from src.database.models.",
        "-- This script only creates indexes whose names are not already present.",
        "SET XACT_ABORT ON;",
        "GO",
    ]
    dialect = mssql.dialect()
    for table in Base.metadata.sorted_tables:
        for index in sorted(table.indexes, key=lambda item: item.name or ""):
            create_statement = "\n".join(
                line.expandtabs(4).rstrip() for line in str(CreateIndex(index).compile(dialect=dialect)).strip().splitlines()
            )
            chunks.extend(
                [
                    f"IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'{index.name}' AND object_id = OBJECT_ID(N'dbo.{table.name}'))",
                    "BEGIN",
                    f"    {create_statement};",
                    "END;",
                    "GO",
                ]
            )
    return "\n".join(chunks) + "\n"


def export_schema(directory: Path = SQL_DIR) -> tuple[Path, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    tables_path = directory / "tables.sql"
    indexes_path = directory / "indexes.sql"
    tables_path.write_text(render_tables(), encoding="utf-8")
    indexes_path.write_text(render_indexes(), encoding="utf-8")
    return tables_path, indexes_path


if __name__ == "__main__":
    for output_path in export_schema():
        print(output_path)

