# SQL Server schema foundation

The database uses Microsoft SQL Server with SQLAlchemy 2.x and pyodbc. SQL
authentication and Windows integrated authentication are supported. The
connection pool checks connections before use and hides SQL parameters from
engine error output.

## Entity relationships

```mermaid
erDiagram
    MachineMaster ||--o{ ProductionHeader : identifies
    ProductionHeader ||--o{ ShiftProduction : contains
    ProductionHeader ||--o{ ValidationErrors : records
    ProductionHeader o|--o{ ProductionHeader : corrected_by
    ShiftProduction ||--o{ HourlyProduction : contains
    HourlyProduction ||--o{ RejectionDetails : has
    RejectionMaster ||--o{ RejectionDetails : classifies
    HourlyProduction ||--o{ BreakdownDetails : has
    BreakdownMaster ||--o{ BreakdownDetails : classifies
    ReportHistory ||--o{ EmailLogs : delivery_history
```

`ExtractionLogs` and `SchedulerLogs` are operational history tables. A
production header represents one uploaded report image. Shift fields are
stored in `ShiftProduction`, and hourly or shift-total measurements are stored
in `HourlyProduction`. Rejection and breakdown details are separate child rows
so one hour can contain more than one code.

## Duplicate and correction rules

- `ProductionHeader.ImageHash` is unique, which prevents the same uploaded
  image from being committed twice.
- Each hourly row has a business `RecordKey` based on production date, machine,
  shift, and hour (or shift total). A filtered unique index permits only one
  active row for that key while retaining superseded correction history.
- There is no unique constraint on machine and production date alone; a report
  can contain several shifts and hourly rows.
- Corrections create a new production header linked by
  `CorrectionOfProductionID`. Approved records are not replaced implicitly.
- `ExcelSyncStatus` and `ExcelRecordCount` track the recoverable SQL-to-Excel
  save sequence. A repeated confirm request reuses the same SQL payload and
  repairs or finishes workbook sync without inserting the SQL rows twice.
- The normalized rejection and breakdown detail tables reference their master
  tables. The printed code legends must be reviewed and loaded as master data
  before code-bearing production records can be saved.

## SQL scripts

The scripts under `src/database/sql` are SQL Server T-SQL. They use
`OBJECT_ID` and `sys.indexes` checks, and they do not drop or truncate tables.
They create missing objects and leave existing objects untouched. If a
database already has a table with a different schema, review a separate
forward-only migration before applying application writes.

Regenerate the table and index scripts from the ORM model after a deliberate
schema change:

```powershell
.\.venv\Scripts\python.exe -m src.database.export_schema
```

Run `tables.sql`, `indexes.sql`, then `views.sql` in SSMS against
`ProductionAnalyticsDB`. The reporting views expose approved production rows
and normalized rejection and breakdown details for the analytics API. Hourly
measurements take precedence over a shift-total row for the same shift to
avoid double counting. The application does not create or alter SQL Server
objects during startup. See [the analytics API guide](analytics_api.md) for
routes, filters, and KPI definitions.

`views.sql` creates `vw_DailyProduction`, `vw_MonthlyProduction`,
`vw_QuarterlyProduction`, `vw_MachinePerformance`, `vw_ShiftPerformance`,
`vw_ComponentPerformance`, `vw_RejectionAnalysis`, `vw_BreakdownAnalysis`,
and `vw_ProductionSummary`, in addition to the four approved-row source views.
The views are additive and leave existing views unchanged.

## Connection configuration

Set `SQL_ENABLED=true`, `SQL_SERVER`, and `SQL_DATABASE` in the private `.env`
file. Use `SQL_AUTH_MODE=windows` for integrated authentication or
`SQL_AUTH_MODE=sql` with `SQL_USERNAME` and `SQL_PASSWORD` for SQL
authentication. `SQL_ODBC_DRIVER` must match an installed Microsoft ODBC
Driver. TLS encryption is enabled by default; keep
`SQL_TRUST_SERVER_CERTIFICATE=no` when using a trusted server certificate.

When `SQL_ENABLED=false`, API confirmation keeps the existing Excel-only save
path. When enabled, it validates and commits the normalized SQL record first,
then calls the existing Excel workflow. The workbook mapping remains unchanged.
If the Excel write or sync-status update fails, the SQL header remains marked
pending or failed so a retry can finish the workflow.

