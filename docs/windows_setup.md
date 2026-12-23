# Windows setup and service operations

These commands use the existing `.venv` in `D:\Production_AI_Agent`. The
startup scripts do not recreate the environment or change `.env`.

## Dependencies and private configuration

From the project directory, install the current requirements into the existing
environment:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Create `.env` only if it does not already exist:

```powershell
if (-not (Test-Path -LiteralPath .env)) {
    Copy-Item .env.example .env
} else {
    Write-Output ".env already exists; it was left unchanged."
}
```

Fill the private configuration locally. Do not put real values in
`.env.example` or commit `.env`.

## SQL Server and ODBC

1. Install the Microsoft ODBC Driver for SQL Server that matches
   `SQL_ODBC_DRIVER` in `.env` (the example uses ODBC Driver 18).
2. Set `SQL_ENABLED=true`, `SQL_SERVER`, `SQL_DATABASE`, and
   `SQL_AUTH_MODE=windows` for Windows integrated authentication. For SQL
   authentication, set `SQL_AUTH_MODE=sql` and enter `SQL_USERNAME` and
   `SQL_PASSWORD` only in private configuration.
3. In SSMS, connect with an account allowed to create the database and run
   `src/database/sql/create_database.sql` while connected to `master`.
4. Select `ProductionAnalyticsDB` and run `tables.sql`, `indexes.sql`, and
   `views.sql` in that order.
5. Add required master data through the approved database administration
   process before confirming production records that reference those codes.

The schema scripts create missing objects and do not drop production tables.
Review existing schema drift and take the normal database backup before
applying schema changes to an established production database. Never expose a
laptop SQL Server port to the public internet.

## Optional local Redis

Docker Desktop can run a local, non-persistent Redis cache bound to loopback:

```powershell
docker compose -f docker-compose.redis.yml up -d redis
```

Set `REDIS_ENABLED=true` and `REDIS_URL=redis://127.0.0.1:6379/0` in `.env`.
Redis is optional; extraction continues when it is disabled or unavailable.
Stop the local cache with `docker compose -f docker-compose.redis.yml down`.

## Start services

For visible logs and interactive stop controls, open separate PowerShell
terminals and run:

```powershell
.\start_backend.ps1
```

```powershell
.\start_frontend.ps1
```

FastAPI listens on `127.0.0.1:8000`; Streamlit listens on its standard local
port. Set the same private `API_KEY` for the frontend and backend. The API
health route is public; application routes require the key.

To start the backend and frontend as hidden child processes, run:

```powershell
.\start_all.ps1
```

This writes unique process metadata and stdout/stderr logs under
`Output\logs`. The command prints the metadata file path. Read it to find
process IDs and log paths; use `Get-Content -Wait <log-path>` to follow a log.
Stop a child with `Stop-Process -Id <process_id>` after reading that run's
metadata. These generated logs are ignored by Git.

Run the scheduler separately after SQL is configured. Set
`SCHEDULER_ENABLED=true` in `.env`, then run:

```powershell
.\start_scheduler.ps1
```

The scheduler exits without starting when disabled and requires
`SQL_ENABLED=true`. It is included by `start_all.ps1` only when
`SCHEDULER_ENABLED=true` is set in the process environment or `.env`.
`EMAIL_ENABLED` remains false and `EMAIL_DRY_RUN` remains true by default, so
scheduled email does not connect to SMTP until an operator deliberately
configures live sending.

## Tests and API checks

```powershell
.\run_tests.ps1
```

For Postman, import `postman/Production_AI_Agent.postman_collection.json` and
`postman/Production_AI_Agent.postman_environment.json`, set the private
`api_key` variable, and run the Collection Runner against local FastAPI. Use
synthetic fixtures. Analytics and report calls require configured SQL Server;
report generation and confirmation write persistent data and should be
excluded from a routine run against a production database. See
`postman/README.md` for the included folder boundaries.

## Deployment boundary

The repository has no Streamlit Cloud or other deployment configuration.
For a cloud deployment, place Streamlit and FastAPI in separate services and
connect over HTTPS. Put `API_KEY` in the Streamlit secret store and keep the
Gemini, SQL Server, Redis, and SMTP credentials on the backend. The backend,
SQL Server, Redis, and scheduler should use private network paths and least
privilege credentials. Use managed secret storage, TLS, service health checks,
and centralized logs. Keep SQL Server off public network interfaces. A cloud
service cannot use the developer laptop's `localhost`; use an approved
private-network deployment or gateway.

For Power BI Service refresh, place an on-premises gateway on a host that can
reach SQL Server. Configure its credentials in Power BI's data-source settings
and grant it read access only to the reporting views and date dimension.
