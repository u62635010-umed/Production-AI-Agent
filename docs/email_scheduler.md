# Report email and scheduler

The API can send a generated monthly or quarterly workbook as an email
attachment. A separate APScheduler process can generate previous-period
reports and send them on a schedule. Both features use SQL Server for delivery
and job history.

## Safe defaults

Email sending is disabled by default (`EMAIL_ENABLED=false`) and dry-run is
enabled (`EMAIL_DRY_RUN=true`). API requests also default `dry_run` to `true`.
In dry-run mode the service builds the email, records a `DryRun` result, and
does not open an SMTP connection. Automated tests use a fake sender and
synthetic workbook data. No live SMTP delivery has been performed.

## Configuration

Set these values in the private `.env` file:

```dotenv
SMTP_HOST=
SMTP_PORT=587
SMTP_USERNAME=
SMTP_PASSWORD=
EMAIL_FROM=
EMAIL_TO=
EMAIL_CC=
EMAIL_BCC=
EMAIL_ENABLED=false
EMAIL_DRY_RUN=true
EMAIL_RETRY_ATTEMPTS=3
SMTP_TIMEOUT_SECONDS=20
SCHEDULER_ENABLED=false
TIMEZONE=Asia/Kolkata
```

Recipient values accept comma or semicolon separated addresses. SMTP port 465
uses implicit TLS; other configured ports use STARTTLS. Keep credentials in
`.env`, which is ignored by Git.

To make a deliberate live send, configure the SMTP credentials and sender,
then set `EMAIL_ENABLED=true` and `EMAIL_DRY_RUN=false`. For API sends, also
pass `"dry_run": false` in the authenticated request. The API key is required
in the `X-API-Key` header.

## API calls

`POST /api/v1/reports/send-email` accepts a report ID and optional `recipients`
and `dry_run` fields. `POST /api/v1/reports/test-email` sends a test message
without an attachment. Both routes return a structured status and record each
report/recipient/mode in `EmailLogs`. Duplicate successful deliveries are
skipped. Failed deliveries use bounded retries and only the exception type is
stored in logs.

Example dry-run request:

```powershell
$headers = @{ "X-API-Key" = $env:API_KEY }
$body = @{ report_id = 1; recipients = @("ops@example.test"); dry_run = $true } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/reports/send-email" -Headers $headers -ContentType "application/json" -Body $body
```

## Monthly and quarterly schedule

Run the scheduler in its own terminal from the project directory:

```powershell
$env:SCHEDULER_ENABLED = "true"
.\.venv\Scripts\python.exe -m src.scheduler.run
```

You can also put the flag in `.env`. The scheduler checks SQL Server and uses
a database application lock so only one scheduler process runs at a time. It
creates the previous complete month on the first day of each month at 09:00
and the previous complete quarter on January, April, July, and October 1 at
09:00, in the configured IANA timezone. At startup it catches up a missed run
if the scheduled time was within the past seven days. Scheduler outcomes are
written to `SchedulerLogs`.

With no email recipients configured, scheduled jobs still generate reports
and record the email step as skipped. With recipients configured but email
disabled or in dry-run mode, the report is generated and the email outcome is
recorded as `DryRun` without SMTP access.

## Integration boundary

Unit tests cover recipient handling, report attachment selection, dry-run
behavior, bounded retries, API authentication, scheduled period selection,
catch-up windows, and duplicate schedule protection. SQL locking, SQL history
tables, network access, credentials, and SMTP delivery require deployment
configuration and have not been exercised against live services.
