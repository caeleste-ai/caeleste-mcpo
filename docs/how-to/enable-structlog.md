# How to enable structlog JSON logging

Enable structured JSON logging so every log line is machine-parseable. **Default: off.**

---

## When to use this

Use structlog when you need to ship logs to a log aggregator (Loki, Datadog, Splunk) that expects JSON, or when you want consistent fields such as `request_id` and `latency_ms` without patching the source.

When `MCPO_STRUCTLOG_ENABLED` is `false` (the default), mcpo uses `logging.basicConfig` with the format `%(asctime)s - %(levelname)s - %(message)s`. Nothing changes for existing deployments until you opt in.

---

## Steps

### 1. Set the env flags

| Flag | Value | Effect |
|------|-------|--------|
| `MCPO_STRUCTLOG_ENABLED` | `true` | Activates structlog; replaces basicConfig. |
| `MCPO_LOG_FORMAT` | `json` (default when structlog enabled) or `console` | Selects JSON renderer or human-readable ConsoleRenderer. |

### 2. Start mcpo with the flags

Via command line:

```bash
MCPO_STRUCTLOG_ENABLED=true MCPO_LOG_FORMAT=json \
  mcpo --port 8000 --api-key "secret" -- uvx mcp-server-time
```

Via Docker:

```bash
docker run --rm -p 8000:8000 \
  -e MCPO_STRUCTLOG_ENABLED=true \
  -e MCPO_LOG_FORMAT=json \
  caeleste-mcpo:wave6 \
  --port 8000 --api-key "secret" -- uvx mcp-server-time
```

### 3. Verify

Log lines on stderr will now be JSON objects:

```json
{"timestamp": "2026-06-02T20:00:00Z", "level": "info", "event": "Started server on http://0.0.0.0:8000"}
```

For human-readable output during development, set `MCPO_LOG_FORMAT=console` instead.

---

## Notes

- `MCPO_LOG_FORMAT` is only read when `MCPO_STRUCTLOG_ENABLED=true`. When structlog is disabled, the format flag has no effect.
- The default value of `MCPO_LOG_FORMAT` when structlog is enabled is `json` (see `observability/logging.py:_select_renderer`).
- structlog uses `structlog.contextvars.merge_contextvars` so any context vars bound in middleware (e.g. `request_id`) appear automatically in every log line for that request.

---

## See also

- [Reference: environment variables](../reference/env-variables.md)
- [Explanation: fork rationale](../explanation/fork-rationale.md)
