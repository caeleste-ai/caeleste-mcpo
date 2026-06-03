# How to enable graceful hot-reload

Reload `config.json` on disk changes without restarting the container and without dropping in-flight requests. **Default: off.**

---

## When to use this

Use graceful reload when you update your `config.json` (add, remove, or reconfigure MCP servers) and cannot afford a container restart. Without this flag, mcpo requires a full restart to pick up config changes.

---

## Steps

### 1. Set the env flags

| Flag | Default | Effect |
|------|---------|--------|
| `MCPO_LIVE_RELOAD` | `false` | Enables file-watcher-triggered graceful reload. |
| `MCPO_DRAIN_TIMEOUT` | `30` | Seconds to wait for in-flight requests to complete before force-closing old routes. Range: `0..300`. |

### 2. Start mcpo with a config file and hot-reload

```bash
docker run --rm -p 8000:8000 \
  -e MCPO_LIVE_RELOAD=true \
  -e MCPO_DRAIN_TIMEOUT=30 \
  -v /path/to/config.json:/config.json \
  caeleste-mcpo:wave6 \
  --config /config.json
```

The `--hot-reload` CLI flag also activates file watching; `MCPO_LIVE_RELOAD=true` enables the graceful in-flight drain on top of that.

### 3. Edit the config file

Make a change to `/path/to/config.json`, for example add a new server:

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

Save the file. The watcher detects the change (debounced 1 s) and triggers reload automatically.

### 4. Verify the reload

```bash
# New server is available immediately after reload
curl -s http://localhost:8000/memory/openapi.json | python3 -m json.tool | head -5
```

Removed servers return 404. Existing in-flight requests complete before old routes are closed.

### 5. Trigger a manual reload (optional)

You can also trigger reload via the admin endpoint when `MCPO_LIVE_RELOAD=true`:

```bash
curl -s -X POST http://localhost:8000/admin/reload \
  -H "Authorization: Bearer secret"
```

---

## What happens during reload

1. The config file change is detected.
2. New config is loaded and validated (env expansion applied if `MCPO_CONFIG_ENV_EXPANSION=true`).
3. Diff is computed: added, removed, updated servers.
4. Removed and updated routes are marked **draining**; new requests to those routes receive 503 until the new route is ready.
5. Mcpo waits up to `MCPO_DRAIN_TIMEOUT` seconds for in-flight requests on draining routes to reach zero.
6. Old sub-apps are unmounted, OpenAPI cache is invalidated.
7. New/updated sub-apps are mounted and their lifespans are started.
8. If the new config is invalid, the previous config stays live and an error is logged.

If the drain timeout expires, old routes are force-closed with a structured `reload_drain_timeout` warning log.

---

## Notes

- `MCPO_LIVE_RELOAD=false` (default) means the file watcher still runs when `--hot-reload` is passed, but drain/swap logic falls back to the legacy behaviour.
- A malformed config file never replaces the live config; the server keeps serving normally.
- OpenAPI caches for affected sub-apps are invalidated on every reload.

---

## See also

- [Reference: environment variables](../reference/env-variables.md)
- [Explanation: graceful reload design](../explanation/graceful-reload-design.md)
