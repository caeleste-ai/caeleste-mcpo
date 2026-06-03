# Reference: metrics catalog

All Prometheus metric series registered by the Caeleste fork when `MCPO_METRICS_ENABLED=true`.

---

## Series

### `mcpo_request_total`

| Field | Value |
|-------|-------|
| Type | Counter |
| Labels | `tool`, `server`, `status`, `transport` |
| Description | Total MCP tool invocations by configured tool and server. |

Label values:

- `tool`: MCP tool name as registered in the server's tool list.
- `server`: `mcpServers` key from `config.json`.
- `status`: `success` or `error`.
- `transport`: transport type string (e.g. `stdio`, `sse`, `streamable-http`).

---

### `mcpo_request_duration_seconds`

| Field | Value |
|-------|-------|
| Type | Histogram |
| Labels | `tool`, `server`, `transport` |
| Description | MCP tool invocation duration in seconds. Default Prometheus histogram buckets. |

---

### `mcpo_openapi_generation_failures_total`

| Field | Value |
|-------|-------|
| Type | Counter |
| Labels | `server` |
| Description | Total OpenAPI endpoint generation failures by configured server. Catches the P0 regression (`PydanticUserError` on `/openapi.json`) immediately. |

---

### `mcpo_mcp_reconnects_total`

| Field | Value |
|-------|-------|
| Type | Counter |
| Labels | `server` |
| Description | Total MCP reconnect events by configured server. |

---

### `mcpo_auth_failures_total`

| Field | Value |
|-------|-------|
| Type | Counter |
| Labels | `provider`, `reason` |
| Description | Total authentication failures by provider and bounded reason. |

Label values:

- `provider`: one of `legacy`, `env`, `file`, `http_callback`.
- `reason`: one of `missing_token`, `invalid_token`, `callback_error`.

All label combinations are pre-initialised to `0` at startup to ensure they appear in the first scrape even before any failure occurs.

---

### `mcpo_active_sessions`

| Field | Value |
|-------|-------|
| Type | Gauge |
| Labels | `server` |
| Description | Active MCP sessions by configured server. |

Initialised to `0` when a server is registered. Incremented when a session starts, decremented when it ends.

---

## Label cardinality

Label values for `tool` and `server` are drawn only from the configured `mcpServers` registry, not from arbitrary request data. This bounds cardinality to the number of configured servers and their registered tools. `status`, `provider`, and `reason` use fixed small sets.

---

## Registry isolation

The fork uses an isolated `CollectorRegistry()` instance rather than the default process-level registry. This prevents metric name conflicts when multiple mcpo instances share a Python process (e.g. during tests).

---

## Scrape path

Default: `/metrics`. Override with `MCPO_METRICS_PATH`.

---

## See also

- [How-to: enable Prometheus metrics](../how-to/enable-prometheus-metrics.md)
- [Reference: environment variables](env-variables.md)
