# Redis extraction cache

Redis is optional. Leave `REDIS_ENABLED=false` for the existing Gemini flow.
To enable caching, set `REDIS_ENABLED=true`, `REDIS_URL`, and a positive
`REDIS_TTL_SECONDS` in the private `.env` file. The default TTL is 86,400
seconds.

For each uploaded image, the API hashes the original bytes with SHA-256. The
cache key also includes a hash of the configured API key (user scope), the
Gemini model version, prompt version, and extraction schema version. A prompt
or schema change therefore uses a different cache entry. The stored value is
only validated `ProductionReport` JSON; uploaded photos and user edits are
never stored in Redis.

`force_refresh=true` bypasses the Redis lookup, calls Gemini, validates the
response, and replaces the cache value only after successful validation.
Malformed cache values are deleted and treated as misses. If Redis cannot be
reached, extraction continues through Gemini. Failed or invalid Gemini results
are not cached.

Extraction responses include `source`, `cached`, measured
`processing_time_seconds`, and process-local metrics for Redis hits, misses,
hit rate, Gemini calls, and average processing time. These counters reset when
the API process restarts; durable extraction logging is planned with the
analytics/logging phase.

Automated tests use an in-memory Redis stub. No live Redis server was
configured during development.

