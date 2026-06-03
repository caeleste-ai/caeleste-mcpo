# Getting started with the Caeleste fork

This tutorial walks you through running the Caeleste MCPO fork with three opt-in features turned on — structured JSON logging, split health endpoints, and Prometheus metrics — against a single stdio MCP server. By the end you will have a running container, verified health probes, and a Prometheus-format metrics page.

**Time required:** about 15 minutes.

**Prerequisites:**

- Docker installed and running locally.
- The local image `caeleste-mcpo:wave6` already built (see below if not).
- `curl` available on your host.

---

## Step 1 — Build the image (if not already done)

```bash
cd /path/to/caeleste-mcpo
docker build -t caeleste-mcpo:wave6 .
```

You should see `Successfully tagged caeleste-mcpo:wave6`.

---

## Step 2 — Start the container

Run the time MCP server through the fork with structured logging, split health endpoints, and Prometheus metrics all enabled:

```bash
docker run --rm -p 8000:8000 \
  -e MCPO_STRUCTLOG_ENABLED=true \
  -e MCPO_LOG_FORMAT=json \
  -e MCPO_SPLIT_HEALTH_ENABLED=true \
  -e MCPO_METRICS_ENABLED=true \
  caeleste-mcpo:wave6 \
  --port 8000 --api-key "tutorial-key" \
  -- uvx mcp-server-time --local-timezone=UTC
```

After a few seconds you will see JSON-formatted log lines on stderr, for example:

```json
{"timestamp": "2026-06-02T20:00:00Z", "level": "info", "event": "Started server on http://0.0.0.0:8000"}
```

---

## Step 3 — Check liveness

```bash
curl -s http://localhost:8000/healthz
```

Expected response:

```json
{"status": "ok"}
```

The `/healthz` endpoint returns 200 as long as the process is alive, regardless of whether any MCP backend is connected.

---

## Step 4 — Check readiness

```bash
curl -s http://localhost:8000/readyz
```

Expected response when the backend is connected:

```json
{"status": "ready"}
```

If the backend has not finished connecting yet, the response is HTTP 503 with `{"status": "not_ready"}`.

---

## Step 5 — Call a tool

```bash
curl -s http://localhost:8000/time/get_current_time \
  -H "Authorization: Bearer tutorial-key" \
  -H "Content-Type: application/json" \
  -d '{}'
```

You should receive the current UTC time in JSON.

---

## Step 6 — Inspect Prometheus metrics

```bash
curl -s http://localhost:8000/metrics | grep mcpo_
```

You will see counters and histograms such as:

```
mcpo_request_total{server="time",status="success",tool="get_current_time",transport="stdio"} 1.0
mcpo_request_duration_seconds_count{server="time",tool="get_current_time",transport="stdio"} 1.0
mcpo_active_sessions{server="time"} 1.0
```

---

## Step 7 — Stop the container

Press `Ctrl-C` in the terminal running the container. Docker will stop it cleanly.

---

## What you have done

You ran the Caeleste MCPO fork with:

- **Structured JSON logging** emitted on stderr.
- **Split health endpoints** at `/healthz` (liveness) and `/readyz` (readiness).
- **Prometheus metrics** at `/metrics` showing per-tool request counts and durations.

You verified all three with `curl` without writing any code.

---

## Next steps

- [Enable graceful hot-reload](../how-to/enable-graceful-reload.md) to reload `config.json` without restarting.
- [Configure auth providers](../how-to/configure-auth-providers.md) to replace the static API key with a file or HTTP callback provider.
- [Write a plugin](../how-to/write-a-plugin.md) to hook into request and reload events.
- [Reference: environment variables](../reference/env-variables.md) for the full list of `MCPO_*` flags.
