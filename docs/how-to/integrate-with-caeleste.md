# How to integrate with Caeleste

Run the Caeleste MCPO fork as the OpenAPI gateway inside a Caeleste deployment, with structured logging, split health endpoints, Prometheus metrics, and graceful reload all enabled. **All fork features default to off.**

---

## When to use this

Use this guide when you are wiring `caeleste-mcpo` into a Caeleste docker-compose stack and want the full production configuration: structured logs, liveness/readiness probes, Prometheus scraping, and config hot-reload.

---

## Prerequisites

- Caeleste stack running (docker-compose or equivalent).
- `caeleste-mcpo:wave6` image available locally or in a registry accessible to the stack.
- A `config.json` with your MCP server definitions.

---

## Step 1 — Prepare config.json

```json
{
  "mcpServers": {
    "time": {
      "command": "uvx",
      "args": ["mcp-server-time", "--local-timezone=UTC"]
    },
    "memory": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-memory"]
    }
  }
}
```

Save this as `/opt/caeleste/mcpo/config.json` on the host (or adjust the path in the volume mount below).

---

## Step 2 — Add the service to docker-compose

```yaml
services:
  mcpo-gateway:
    image: caeleste-mcpo:wave6
    command:
      - "--port"
      - "8000"
      - "--api-key"
      - "${MCPO_API_KEY}"
      - "--config"
      - "/config.json"
    ports:
      - "8000:8000"
    volumes:
      - /opt/caeleste/mcpo/config.json:/config.json:ro
    environment:
      MCPO_STRUCTLOG_ENABLED: "true"
      MCPO_LOG_FORMAT: "json"
      MCPO_SPLIT_HEALTH_ENABLED: "true"
      MCPO_METRICS_ENABLED: "true"
      MCPO_LIVE_RELOAD: "true"
      MCPO_DRAIN_TIMEOUT: "30"
      MCPO_CONFIG_ENV_EXPANSION: "true"
    healthcheck:
      test: ["CMD", "curl", "-sf", "http://localhost:8000/healthz"]
      interval: 10s
      timeout: 5s
      retries: 3
      start_period: 15s
    restart: unless-stopped
```

Set `MCPO_API_KEY` in your `.env` file or Caeleste secrets store.

---

## Step 3 — Start the service

```bash
docker compose up -d mcpo-gateway
docker compose logs -f mcpo-gateway
```

You should see JSON log lines confirming the servers mounted.

---

## Step 4 — Verify with curl

```bash
# Liveness
curl -sf http://localhost:8000/healthz
# {"status": "ok"}

# Readiness
curl -sf http://localhost:8000/readyz
# {"status": "ready"}

# Tool call
curl -s http://localhost:8000/time/get_current_time \
  -H "Authorization: Bearer ${MCPO_API_KEY}" \
  -H "Content-Type: application/json" \
  -d '{}'

# Metrics
curl -s http://localhost:8000/metrics | grep mcpo_active_sessions
# mcpo_active_sessions{server="time"} 1.0
# mcpo_active_sessions{server="memory"} 1.0
```

---

## Step 5 — Configure Prometheus to scrape mcpo

In your `prometheus.yml`:

```yaml
scrape_configs:
  - job_name: caeleste-mcpo
    static_configs:
      - targets: ["mcpo-gateway:8000"]
    metrics_path: /metrics
```

---

## Step 6 — Test graceful config reload

Edit `/opt/caeleste/mcpo/config.json` on the host to add or remove a server entry. Within one second (watchdog debounce) mcpo detects the change, drains in-flight requests, and swaps routes — without restarting the container.

```bash
# Confirm the new route appears (or old one returns 404)
curl -sf http://localhost:8000/time/openapi.json > /dev/null && echo "route alive"
```

---

## Environment variable summary for this integration

| Variable | Recommended value | Purpose |
|----------|-------------------|---------|
| `MCPO_STRUCTLOG_ENABLED` | `true` | JSON logs for log aggregator. |
| `MCPO_LOG_FORMAT` | `json` | Machine-parseable output. |
| `MCPO_SPLIT_HEALTH_ENABLED` | `true` | `/healthz` and `/readyz` for Docker healthcheck. |
| `MCPO_METRICS_ENABLED` | `true` | Prometheus scraping. |
| `MCPO_LIVE_RELOAD` | `true` | Config hot-reload without restart. |
| `MCPO_DRAIN_TIMEOUT` | `30` | Seconds to drain in-flight requests on reload. |
| `MCPO_CONFIG_ENV_EXPANSION` | `true` | Expand `${VAR}` in config values from container env. |

---

## See also

- [Reference: environment variables](../reference/env-variables.md)
- [Reference: metrics catalog](../reference/metrics-catalog.md)
- [How-to: enable graceful reload](enable-graceful-reload.md)
- [How-to: enable Prometheus metrics](enable-prometheus-metrics.md)
