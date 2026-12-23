# Monthly and quarterly Excel reports

FastAPI generates consolidated reports from approved SQL Server data and saves
them under `Output/reports`. The original daily workbook and its mapping are
not used as a report template or modified by this flow.

## Generate a report

The authenticated routes accept `X-API-Key`:

- `POST /api/v1/reports/monthly` generates the previous complete month.
- `POST /api/v1/reports/monthly?year=2026&month=2` generates a specified month.
- `POST /api/v1/reports/quarterly` generates the previous complete quarter.
- `POST /api/v1/reports/quarterly?year=2026&quarter=1` generates a specified quarter.
- `GET /api/v1/reports/history` lists generated report metadata.
- `GET /api/v1/reports/download/{report_id}` downloads a report recorded in SQL.

Filenames follow `Production_Monthly_YYYY_MM.xlsx` and
`Production_Quarterly_YYYY_QN.xlsx`. A report with an existing period filename
returns HTTP 409; generation never overwrites that file. The report history row
is written after the workbook is successfully generated. If history storage
fails, the new workbook is removed and the API returns an error.

## Worksheets

Each report contains Executive Summary, Production Summary, Machine
Performance, Shift Performance, Component Analysis, Rejection Analysis,
Breakdown Analysis, Target vs Actual, Production Trends, and Detailed
Production Data. Sheets have filters and frozen headers. Reports include a
daily production chart, a machine target-versus-actual chart, target
achievement formatting, prior-period KPI comparisons, and row-completeness
counts.

The generator reads the approved reporting views and uses the same target-unit,
availability, and cavity-count completeness rules as the analytics API. It
does not include rejected or unapproved records. Report generation and report
download have not been tested against a live SQL Server; automated tests use
synthetic data and a temporary output folder.
