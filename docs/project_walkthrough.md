# Project walkthrough

## Architecture

### Existing workflow

```mermaid
flowchart LR
    Operator --> Streamlit
    Streamlit --> ImagePreparation
    ImagePreparation --> GeminiVision
    GeminiVision --> ReviewAndValidation
    ReviewAndValidation --> ExcelMapping
    ExcelMapping --> ExistingDailyWorkbook
```

The user reviews extracted values before confirmation. The Excel mapping and
daily workbook remain the existing output path.

### Extended workflow

```mermaid
flowchart LR
    Operator --> Streamlit
    Streamlit --> FastAPI
    FastAPI --> ImagePreparation
    ImagePreparation --> RedisCache
    RedisCache -->|miss| GeminiVision
    GeminiVision -->|validated result| RedisCache
    RedisCache -->|cached or new result| HumanReview
    HumanReview --> SQLServer
    HumanReview --> ExistingExcelAdapter
    SQLServer --> ApprovedViews
    ApprovedViews --> AnalyticsDashboard
    ApprovedViews --> MonthlyQuarterlyReports
    MonthlyQuarterlyReports --> EmailService
    Scheduler --> MonthlyQuarterlyReports
    EmailService --> SMTP
    ApprovedViews --> PowerBIViews
    PowerBIViews --> PowerBI
```

Redis, SQL Server, email, and the scheduler are optional configured services.
The Excel adapter uses the existing mapped workflow. The Power BI objects are
integration assets; a PBIX report is not part of the repository.

## Verified project capabilities

- FastAPI has request IDs, API-key protection, validated image upload routes,
  report validation, confirmation, production history, analytics, report
  generation/download, and email endpoints.
- SQL persistence is approval-gated and uses normalized production, shift,
  hourly, rejection, and breakdown records. Duplicate image and active-record
  protection are covered with repository tests.
- Redis caching is optional. Tests cover cache scope, validation, force
  refresh, and unavailable-cache fallback with test doubles.
- SQL analytics and Streamlit reporting use approved records and preserve the
  hourly versus shift-total no-double-count rule.
- Monthly and quarterly reports are generated in synthetic temporary folders.
- Email and scheduler tests use a fake email sender and repository doubles;
  no SMTP delivery is performed by the test suite.
- Excel mapping regression tests operate on temporary copies. The existing
  private workbook is not used as test data.

## Manual configuration and current limits

- Configure SQL Server, ODBC Driver 18 (or the selected driver), authentication,
  master data, and the additive schema scripts before enabling SQL features.
- Configure Redis only if the cache is wanted. The supplied Docker Compose
  file binds local Redis to loopback and does not enable persistence.
- Configure SMTP and explicitly change both email gates before a real send.
  Live email delivery and provider behavior have not been tested.
- Configure `SCHEDULER_ENABLED=true` only in the intended scheduler process;
  production schedule execution and SQL application locking have not been
  exercised against a live database.
- Gemini calls were not made by automated tests. Real handwritten extraction
  quality and response time have not been measured.
- SQL DDL compiles against the SQL Server dialect in tests, but schema scripts,
  queries, locks, and migrations have not run against a live SQL Server.
- Power BI views and the date dimension have not been run against a live
  database. DAX has not been loaded into a Power BI model. No PBIX file exists.
- Postman JSON files parse, but the Collection Runner was not executed against
  live FastAPI, Gemini, Redis, SMTP, or SQL Server services.
- The repository contains no existing Streamlit Cloud deployment
  configuration. Deployment and gateway setup remain operator work.
- Startup scripts were syntax-checked but not used to launch background
  services during development. `start_all.ps1` stores its logs under ignored
  `Output\logs` and launches hidden child processes.

## Interview questions and concise answers

**Why put FastAPI between Streamlit and production services?**
It gives the UI one authenticated API boundary and keeps extraction,
validation, SQL access, and report generation in backend services.

**How was the existing Excel workflow preserved?**
The confirmation path adapts reviewed production data into the existing Excel
manager. Mapping regression tests use temporary workbook copies and check
expected cells and workbook structure.

**How do you avoid duplicate production writes?**
The database stores image and payload identities and enforces active-record
uniqueness. A correction must be explicit, and the prior record is
superseded rather than silently overwritten.

**Why use normalized SQL tables instead of one wide report table?**
The report, shift, hourly row, and multi-code rejection/breakdown details have
different grains. Separate tables preserve those relationships and prevent
multi-code details from multiplying production counts.

**How does Redis caching avoid wrong reuse?**
The key includes image content identity and extraction configuration scope.
Only validated extraction results are stored; cache failure falls through to
the extraction service.

**How are missing, unreadable, and zero values treated?**
Field status is retained. A true zero remains numeric, while blank or
unreadable values are not silently converted into observed production data.
Review and confirmation happen before persistence.

**How are shift timestamps handled?**
The configured shifts have eight rows each. Shift 3 timestamps cross midnight
while `ProductionDate` remains the date printed on the production sheet.

**Why are the report facts separate in the Power BI model?**
Hourly production, shift targets, rejection details, and breakdown details
have different grains. Separate facts prevent target or shot totals from
being multiplied when one row has multiple detail codes.

**Which integrations have been proven live?**
The automated tests prove local application behavior with synthetic data and
mocks. SQL Server, Redis, SMTP, Gemini, Power BI, and cloud deployment still
need configuration and live integration checks.

## Resume bullets based on implemented code

- Extended an existing Streamlit and Gemini production-sheet workflow with an
  authenticated FastAPI backend while retaining the mapped Excel confirmation
  path.
- Added SQL Server persistence for reviewed production, shift, hourly,
  rejection, and downtime records with duplicate protection and correction
  history.
- Built optional Redis extraction caching, approved-data analytics, and
  monthly and quarterly Excel report generation.
- Added dry-run-first report email services and APScheduler jobs with SQL
  history and a single-process database lock.
- Prepared Power BI SQL views, a refreshable date dimension, a star-model
  relationship guide, and DAX measures.
- Added synthetic regression and service tests; the current local suite passes
  84 tests. External service integration remains unverified.
