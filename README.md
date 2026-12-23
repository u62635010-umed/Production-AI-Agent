# HPDC Production AI Agent

A Streamlit application that extracts information from handwritten High Pressure Die Casting (HPDC) production reports, lets an operator review and correct the results, and writes confirmed records to an Excel workbook.

## What it does

- Accepts production report photographs and prepares them for image analysis.
- Uses the Gemini API to extract report fields and hourly or shift entries.
- Provides a review step before any confirmed record is written.
- Validates values, flags missing fields, and checks for duplicate images or conflicting records.
- Maintains production history, an audit sheet, summaries, charts, and local workbook backups.
- Includes synthetic demo data for exploring the review interface; demo records are not saved as production records.

## Requirements

- Python 3.11 or later
- A Gemini API key for image extraction

## Set up on Windows

From the project directory, create and activate a virtual environment, then install the dependencies:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Create a local environment file only if it does not already exist:

```powershell
if (-not (Test-Path -LiteralPath .env)) {
    Copy-Item .env.example .env
} else {
    Write-Output ".env already exists; it was left unchanged."
}
```

Set `GEMINI_API_KEY` in `.env`. The example file contains a placeholder only. `GEMINI_MODEL` and `SAVE_UPLOADS` can be adjusted there as needed. Keep `.env` private; Git ignores it.

Prepare a local workbook from the clean template:

```powershell
Copy-Item Templates/production_sheet.template.xlsx Templates/production_sheet.xlsx
```

The included workbook is empty. The local production workbook and generated outputs are excluded from Git.

## Run

```powershell
streamlit run app.py
```

Upload a report photograph, review the extracted fields and rows, resolve any flagged values, and select **Confirm and Update Excel** to save the confirmed record to the local workbook.

For the separated backend and frontend, use `start_backend.ps1` and
`start_frontend.ps1` in separate PowerShell terminals. `start_all.ps1` starts
both as hidden child processes and records their process IDs and logs in the
ignored `Output\logs` directory. `start_scheduler.ps1` starts the optional
SQL-backed scheduler when enabled in `.env`. See [Windows setup and service
operations](docs/windows_setup.md).

## FastAPI backend (initial integration)

The Streamlit app uses FastAPI for extraction and confirmation when `API_KEY` is configured and the API is reachable. If the backend cannot be reached, the current local workflow remains available. The Gemini key stays in the backend process environment and is not sent by the API client. With `SQL_ENABLED=false`, confirmation writes through the existing Excel workflow. With `SQL_ENABLED=true`, confirmation first commits reviewed production data to SQL Server and then updates Excel through the unchanged mapping; the API tracks pending Excel synchronization for safe retries.

Set a local API key in `.env` (do not commit it), then start the backend in one PowerShell terminal:

```powershell
$env:API_KEY = "replace-with-a-long-random-local-secret"
.\.venv\Scripts\python.exe -m uvicorn src.backend.main:app --host 127.0.0.1 --port 8000
```

Set the same `API_KEY` for Streamlit, or put it in the same local `.env`, then start the frontend in another terminal:

```powershell
streamlit run app.py
```

FastAPI docs are available at `http://127.0.0.1:8000/docs`. `GET /health` is public; the `/api/v1/*` routes require the `X-API-Key` header. The API provides single and batch image extraction, report validation, confirmed persistence, and SQL-backed analytics. Uploads accept JPG, JPEG, PNG, and WEBP and are limited to 30 MB each. Optional Redis caching supports `force_refresh` on extraction requests. Streamlit keeps the existing workbook dashboard and adds a SQL Analytics tab for approved records, date filters, KPI cards, production trends, and rejection/breakdown analysis.

For a direct API check, use a non-production image and replace the placeholder key:

```powershell
curl.exe -H "X-API-Key: replace-with-a-long-random-local-secret" -F "file=@sample.png" http://127.0.0.1:8000/api/v1/extract
```

## SQL Server schema foundation

The additive SQL Server schema is under `src/database/sql`. In SSMS, run `create_database.sql` while connected to `master`, then run `tables.sql`, `indexes.sql`, and `views.sql` against `ProductionAnalyticsDB`. These scripts create missing objects and do not drop or truncate existing tables. Set the `SQL_*` values in the private `.env` to enable SQL Server connections. See [the schema guide](docs/sql_server_schema.md) for authentication setup and the ER diagram, and [the analytics API guide](docs/analytics_api.md) for KPI and filter details.

Consolidated monthly and quarterly Excel reports use approved SQL Server data and are saved to `Output/reports` without changing the daily workbook. Generate the previous complete period from the SQL Analytics tab or the reporting API. See [the reporting guide](docs/reporting.md) for report sheets, routes, and file behavior.

Report email is disabled and in dry-run mode by default. The optional APScheduler process runs monthly and quarterly report jobs from SQL Server and can email reports when explicitly enabled. See [the email and scheduler guide](docs/email_scheduler.md) for SMTP configuration, API calls, schedule times, and Windows startup commands.

Power BI integration assets include star-shaped approved-data views, a refreshable date dimension, model relationships, connection and refresh guidance, and DAX measures. They are readiness materials only; no PBIX dashboard has been created or verified. See [the Power BI guide](powerbi/README.md).

## Redis extraction cache

Redis caching is optional and disabled by default. Set `REDIS_ENABLED=true`, `REDIS_URL`, and `REDIS_TTL_SECONDS` in `.env` to enable it. Only validated extraction JSON is cached; a Redis outage falls through to Gemini. See [the cache guide](docs/redis_cache.md) for cache-key scope, force refresh, metrics, and limits.

## Data and privacy

Production workbooks, generated backups and logs, uploaded photographs, `.env`, virtual environments, and cache folders are excluded by `.gitignore`. Do not add production data, photographs, or API keys to the repository. Uploaded originals are not retained by default; the application can retain them locally when that option is enabled.

## Tests

Run the automated suite with:

```powershell
.\run_tests.ps1
```

The most recent full local run completed with 84 passing tests. The tests use
synthetic workbook/report content and mocks; this result does not verify live
Gemini, SQL Server, Redis, SMTP, Power BI, Postman Runner, or cloud deployment.
See the [project walkthrough](docs/project_walkthrough.md) for the architecture,
known limits, integration boundaries, and interview notes.
