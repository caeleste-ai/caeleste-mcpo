# How to enable Prometheus metrics

Expose a `/metrics` endpoint in Prometheus text format for scraping by Prometheus, Grafana Agent, or any compatible collector. **Default: off.**

---

## When to use this

Use Prometheus metrics when you want to alert on tool error rates, track per-server active sessions, or catch OpenAPI generation failures (the P0 regression) immediately in production.

Without this flag, no `/metrics` route exists and no metric series are registered.

---

## Steps

### 1. Set the env flags

| Flag | Default | Effect |
|------|---------|--------|
| `MCPO_METRICS_ENABLED` | `false` | Registers all metric series and mounts `/metrics`. |
| `MCPO_METRICS_PATH` | `/metrics` | Override the scrape path (must start with `/`). |

### 2. Start mcpo

```bash
docker run --rm -p 8000:8000 \
  -e MCPO_METRICS_ENABLED=true \
  caeleste-mcpo:wave6 \
  --port 8000 --api-key "secret" -- uvx mcp-server-time
```

### 3. Verify the metrics endpoint

```bash
curl -s http://localhost:8000/metrics | grep "^mcpo_"
```

You should see the registered series even before any tools are called:

```
mcpo_auth_failures_total{provider="env",reason="invalid_token"} 0.0
mcpo_auth_failures_total{provider="env",reason="missing_token"} 0.0
mcpo_active_sessions{server="time"} 1.0
```

### 4. Call a tool and observe the counter

```bash
curl -s http://localhost:8000/time/get_current_time \
  -H "Authorization: Bearer secret" \
  -H "Content-Type: application/json" \
  -d '{}'

curl -s http://localhost:8000/metrics | grep mcpo_request_total
```

Expected:

```
mcpo_request_total{server="time",status="success",tool="get_current_time",transport="stdio"} 1.0
```

### 5. Configure Prometheus to scrape

Add a scrape job to your `prometheus.yml`:

```yaml
scrape_configs:
  - job_name: mcpo
    static_configs:
      - targets: ["localhost:8000"]
    metrics_path: /metrics
```

If you changed `MCPO_METRICS_PATH`, update `metrics_path` accordingly.

---

## Notes

- The metrics registry is isolated (`CollectorRegistry()`); it does not share the default process-level registry. This prevents conflicts when multiple mcpo instances run in the same Python process during tests.
- Label cardinality is bounded: `tool` and `server` values come only from the configured `mcpServers` registry, not from arbitrary request paths.
- The `/metrics` route is not protected by API key auth; add a network-level restriction if you need to restrict access.

---

## See also

- [Reference: metrics catalog](../reference/metrics-catalog.md)
- [Reference: environment variables](../reference/env-variables.md)
- [Explanation: fork rationale](../explanation/fork-rationale.md)
