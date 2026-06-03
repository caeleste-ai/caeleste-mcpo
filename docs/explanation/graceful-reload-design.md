# Explanation: graceful reload design

Why the graceful reload works the way it does, and the tradeoffs made.

---

## The problem with the original `unmount_servers()`

The upstream `unmount_servers()` function removed server names from an internal routing dict but did not mutate `main_app.router.routes` — the live Starlette list that Uvicorn dispatches against. The consequence:

- After "removing" a server, `GET /<server>/docs` continued to return a working UI.
- `main_app.openapi_schema` was never invalidated, so `GET /openapi.json` kept advertising removed backends until the process restarted.
- Sub-app lifespans and MCP session managers were not closed, leaving zombie subprocesses and open connections.

The fix requires:

1. Mutating `main_app.router.routes` directly to remove stale `Mount` entries.
2. Setting `main_app.openapi_schema = None` to invalidate the cache.
3. Closing stored lifespan contexts and MCP sessions.

---

## In-flight request safety

Simply removing a route while a request is in flight would cause that request to lose its handler mid-execution. The graceful reload protocol avoids this with a three-phase approach:

### Phase 1 — Mark draining

Removed and updated routes are moved to `RouteState.DRAINING`. A per-route middleware (`attach_route_entry`) increments and decrements an `in_flight` counter for every request. New requests to draining routes receive 503.

### Phase 2 — Wait

The reload coroutine calls `wait_for_drain()`, which waits on each route's internal `asyncio.Event` until `in_flight` reaches zero or `MCPO_DRAIN_TIMEOUT` seconds have elapsed.

If the drain timeout expires, a structured `reload_drain_timeout` warning is logged with the route names and in-flight counts. The swap proceeds anyway to satisfy the guarantee that a config change always takes effect (constraint C6 from the fork plan).

### Phase 3 — Swap

Old sub-apps are unmounted. New sub-apps are mounted and their lifespans started. `main_app.openapi_schema` is invalidated. `main_app.state.config_data` is updated. Plugin `on_config_reload` hooks are notified.

---

## Rollback on error

If any exception occurs during the swap, the reload function restores:

- `main_app.router.routes` from a pre-reload snapshot.
- `main_app.openapi_schema` from the snapshot.
- `main_app.state.active_lifespans` from the snapshot.

This means a failed reload leaves the gateway serving the previous config without interruption.

---

## Route registry and `RouteState`

Each mounted server has a `RouteEntry` stored in `app.state.route_registry`:

```python
class RouteState(Enum):
    ACTIVE = "active"
    DRAINING = "draining"
    CLOSED = "closed"
```

The in-flight counter and drain event are owned by `RouteEntry`. The middleware attached to each sub-app increments/decrements the counter on every request.

---

## Lifespan management

FastAPI sub-apps can have async lifespan context managers. The reload logic explicitly enters sub-app lifespans on mount and stores them in `main_app.state.active_lifespans[server_name]`. On unmount, stored lifespans are exited. This prevents sub-app startup/shutdown hooks from being silently skipped.

---

## Relationship to `MCPO_LIVE_RELOAD`

The `MCPO_LIVE_RELOAD=true` flag enables the file-watcher-triggered path. When the watcher fires, it calls `graceful_reload()` in the config reload module instead of the legacy path. The drain/swap logic itself is always available via the programmatic API; the flag controls only whether the file watcher triggers it automatically.

---

## Tradeoffs

| Decision | Tradeoff |
|----------|---------|
| Mutate `router.routes` list directly | Relies on Starlette's route list being a mutable Python list; no public API. Necessary because Starlette/FastAPI has no `unmount()`. |
| Per-route `asyncio.Event` for drain signalling | Simple and correct for single-process Uvicorn. Would not work across multiple workers without a shared store. |
| Force-swap after drain timeout | Guarantees config changes always take effect (C6). The alternative — refusing the reload — would make config management unreliable. |
| Plugin hooks notified after swap | Plugins see the committed state, not the transitional state. Simpler to reason about. |

---

## See also

- [How-to: enable graceful reload](../how-to/enable-graceful-reload.md)
- [Reference: environment variables](../reference/env-variables.md)
- [Explanation: fork rationale](fork-rationale.md)
