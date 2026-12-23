# Production analytics API

Analytics is served by FastAPI from SQL Server reporting views. The routes
require `X-API-Key` and return the standard API envelope. Enable the SQL
connection with `SQL_ENABLED=true`, and install `tables.sql`, `indexes.sql`,
then `views.sql` before requesting analytics. When SQL is disabled, analytics
routes return HTTP 503 with `sql_server_not_enabled`.

## Routes

| Route | Result |
| --- | --- |
| `GET /api/v1/analytics/summary` | Total shots, OK and rejected shots, rejection and quality percentages, breakdown minutes, shot target and achievement, plus row completeness counts. |
| `GET /api/v1/analytics/metrics` | Process-local image request, Gemini call, Redis hit-rate, and average extraction-time counters. |
| `GET /api/v1/analytics/machine` | Production and target KPIs grouped by machine. |
| `GET /api/v1/analytics/shift` | Production and target KPIs grouped by shift. |
| `GET /api/v1/analytics/component` | Production and target KPIs grouped by component. |
| `GET /api/v1/analytics/hourly` | Hourly trend by production date, shift, and hour. |
| `GET /api/v1/analytics/daily` | Daily production trend. |
| `GET /api/v1/analytics/monthly` | Monthly production trend. |
| `GET /api/v1/analytics/quarterly` | Quarterly production trend. |
| `GET /api/v1/analytics/periods` | MTD, QTD, YTD, and month/quarter growth compared with the same elapsed period before. Accepts optional `as_of_date`. |
| `GET /api/v1/analytics/rejection` | Rejection quantity Pareto with per-code and cumulative percentages. |
| `GET /api/v1/analytics/breakdown` | Breakdown minute Pareto with per-code and cumulative percentages. |
| `GET /api/v1/production` | Paged history of approved production shifts. |
| `GET /api/v1/production/{production_id}` | Approved production header and shift summaries for one production ID. |

Analytics summary, grouped, trend, Pareto, and production-history list routes
accept these optional filters. Metrics and production-detail routes do not:

| Query parameter | Meaning |
| --- | --- |
| `start_date`, `end_date` | Inclusive production date range in `YYYY-MM-DD` form. `start_date` must not be later than `end_date`. |
| `machine_id` | Exact machine ID. |
| `shift_number` | Shift number from 1 through 3. |
| `component_name`, `operator_name` | Exact dimension values. |

The machine, shift, component, trend, Pareto, and production-history routes
also accept `limit` (1–500, default 100) and `offset` (default 0). Grouping and
paging are performed in SQL Server. All user values are bound SQL parameters.

## KPI rules

- Only production headers with `RecordStatus = Approved` and
  `ValidationStatus = Approved`, and active hourly rows with approved
  validation, appear in the reporting views.
- Hourly rows are included when present. A shift-total row is included only
  when that shift has no active hourly rows, preventing hourly and shift totals
  from being counted together.
- Production targets are summed into shot-target KPIs only when `TargetUnit`
  is `shot` or `shots`, ignoring letter case and surrounding spaces.
- Rejection percentage is rejected shots divided by total shots. Quality
  percentage is OK shots divided by total shots. Target achievement is actual
  shots divided by shot target. Percentages are null when the denominator is
  zero or missing, and sums remain null when no measurement has been recorded.
- Breakdown minutes and rejection/breakdown details come from their normalized
  production detail rows. They are not reconstructed from a free-text code.
- The summary counts record completeness separately so a missing measurement
  is not silently presented as a confirmed zero.
- Theoretical pieces are `TotalShots * CavityCount` per production row. The
  summary returns null unless every row with a total shot measurement also has
  a positive reviewed cavity count.
- Machine availability uses approved planned shift minutes and breakdown
  minutes. It is returned only when every selected approved shift is complete:
  eight hourly rows or one shift-total row, measured planned time, and a
  breakdown-minute value on every included row. It remains null when any of
  those inputs are incomplete or downtime exceeds the planned shift.
- MTD and QTD growth compare with the same elapsed dates in the previous
  month or quarter. If the comparison period has no measured shots, growth is
  null. `as_of_date` defaults to the API server's local date. Period-to-date
  values honor machine, shift, component, and operator filters; they do not
  apply the optional `start_date` or `end_date` query filters.
- Extraction metrics are process-local counters and reset when FastAPI
  restarts. Redis hit rate is unavailable when Redis is disabled. They are not
  historical SQL totals.

## Example

```powershell
curl.exe -H "X-API-Key: replace-with-your-local-key" `
  "http://127.0.0.1:8000/api/v1/analytics/summary?start_date=2026-01-01&end_date=2026-01-31&machine_id=M-01"
```

The current aggregate queries and view script are covered with synthetic
session tests. No live SQL Server was configured during development.
