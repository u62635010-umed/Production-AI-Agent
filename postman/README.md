# Postman collection

Import `Production_AI_Agent.postman_collection.json` and
`Production_AI_Agent.postman_environment.json` into Postman. Select the
**Production AI Agent - Local** environment, then set `api_key` to the same
local API key used by FastAPI. The sample image and invalid-file variables
default to synthetic fixtures in this repository.

Start FastAPI at `http://127.0.0.1:8000` before running the collection. Image
extraction calls the configured Gemini service, so use only the included
synthetic image or other non-confidential test data. Collection Runner requests
cover health, invalid API key, single and batch extraction, invalid file type,
and report validation. If SQL Server and `views.sql` are configured, run the
optional SQL Analytics folder for summary, machine, shift, component,
rejection Pareto, breakdown Pareto, and approved production history routes.
Monthly and quarterly report generation are documented separately and are not
included in Collection Runner because they create persistent output files.
Confirmation is tested by pytest against a temporary
workbook; it is omitted from the collection runner because it writes rows to
the backend's configured workbook.

The report email endpoints are documented in `docs/email_scheduler.md`.
Their request bodies default to dry-run; use synthetic report IDs and
recipients when checking the routes. A live email requires deliberate
environment and request settings and is not part of the Collection Runner.

Run the full Collection Runner after selecting the environment. The collection
checks status codes, response fields, request IDs, cache metadata, and response
times where those fields exist. Analytics requests require SQL Server and the
additive reporting views described in `docs/analytics_api.md`.

