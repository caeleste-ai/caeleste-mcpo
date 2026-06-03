# How to split health endpoints

Add dedicated `/healthz` (liveness) and `/readyz` (readiness) endpoints to your MCPO instance. **Default: off.**

---

## When to use this

Use split health endpoints when you run mcpo behind a container orchestrator (Kubernetes, Nomad, Docker Swarm) or a load balancer that distinguishes between:

- **Liveness**: is the process alive and able to handle traffic?
- **Readiness**: has it finished initializing and connected to its backends?

Without this flag, mcpo exposes only the upstream `/` and `/docs` routes and does not provide dedicated health paths.

---

## Steps

### 1. Set the env flag

| Flag | Value | Effect |
|------|-------|--------|
| `MCPO_SPLIT_HEALTH_ENABLED` | `true` | Mounts `/healthz` and `/readyz` on the main app. |

### 2. Start mcpo

```bash
docker run --rm -p 8000:8000 \
  -e MCPO_SPLIT_HEALTH_ENABLED=true \
  caeleste-mcpo:wave6 \
  --port 8000 --api-key "secret" -- uvx mcp-server-time
```

### 3. Configure your orchestrator probes

Kubernetes example:

```yaml
livenessProbe:
  httpGet:
    path: /healthz
    port: 8000
  initialDelaySeconds: 5
  periodSeconds: 10

readinessProbe:
  httpGet:
    path: /readyz
    port: 8000
  initialDelaySeconds: 5
  periodSeconds: 10
  failureThreshold: 3
```

### 4. Verify manually

```bash
# Liveness — always 200 while the process runs
curl -s http://localhost:8000/healthz
# {"status": "ok"}

# Readiness — 200 when config is loaded and no failure flags are set
curl -s http://localhost:8000/readyz
# {"status": "ready"}
```

If the application has not finished loading its config, `/readyz` returns HTTP 503:

```json
{"status": "not_ready"}
```

---

## Endpoint behaviour reference

| Endpoint | Success | Failure condition |
|----------|---------|-------------------|
| `GET /healthz` | `200 {"status": "ok"}` | Never fails while the process is alive. |
| `GET /readyz` | `200 {"status": "ready"}` | `503 {"status": "not_ready"}` when `app.state.config_data` is absent or any readiness flag on `app.state` is `False`. |

Both endpoints are excluded from the OpenAPI schema (`include_in_schema=False`).

---

## Notes

- When `MCPO_SPLIT_HEALTH_ENABLED=false` (default) these routes do not exist; requests to `/healthz` or `/readyz` return 404.
- The readiness check inspects well-known flag names on `app.state` (`health_check_passed`, `health_check`, `ready`, `is_ready`, `healthy`). A flag value of `False` triggers not-ready; absent flags are ignored.

---

## See also

- [Reference: environment variables](../reference/env-variables.md)
- [Explanation: fork rationale](../explanation/fork-rationale.md)
