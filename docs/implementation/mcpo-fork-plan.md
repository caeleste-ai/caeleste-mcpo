# MCPO Fork Implementation Plan (P0-P5)

## 1. Executive Summary

This plan turns the Caeleste MCPO fork into a permanently maintained, opt-in control-plane gateway across seven waves. Wave A fixes the production-blocking Pydantic/FastAPI OpenAPI crash first, using a concurrent reproducer and `TypeAdapter.rebuild()` as mandated. Waves B and F split observability into an early health/logging foundation and later Prometheus metrics. Wave C adds local-only config env expansion, Wave D makes route reloads graceful and restart-free, Wave E replaces both legacy static API-key comparisons with TTL-cached pluggable auth providers, and Wave G adds startup-discovered external plugins via Python entry points. Dependency order is A -> B -> C -> D -> E -> F -> G, with reload depending on safe config parsing and auth/metrics/plugins depending on stable lifecycle hooks. Total wave count: 7.

Grounding sources: wishlist P0-P5 and RCA (`docs/implementation/mcpo-fork-wishlist.md:15-66`, `74-118`, `122-168`, `171-214`, `217-250`, `254-298`, `337-406`), implementation loci in `main.py`, `utils/main.py`, `utils/auth.py`, `utils/config_watcher.py`, and dependency floors in `pyproject.toml:12-16`.

## 2. Hard Constraints

- **C1 PERMANENT FORK**: Never merge upstream `open-webui/mcpo`. No upstream-compat constraint. Aggressive refactors allowed.
- **C2 OPT-IN**: All new features behind env flags, default-off, backward compatible at runtime.
- **C3 NO BREAKING DEPS**: Pin new deps with `~=`.
- **C4 TYPE SAFETY**: No `as any`, no `# type: ignore`. Pydantic v2 idioms.
- **C5 NO HOT-PATH ALLOCATIONS**: Auth providers cache with TTL.
- **C6 GRACEFUL RELOAD**: Config changes MUST NOT require container restart. In-flight requests complete; new requests use new config.
- **C7 OBSERVABLE**: structlog JSON + Prometheus + split `/healthz`/`/readyz`. NO OpenTelemetry.
- **C8 EXTENSIBLE**: Plugin surface via Python `entry_points`, discovered at startup. Plugins live OUTSIDE this repo.

## 3. Architecture Deltas

- `mcpo/config/expander.py`
  - Exports `expand_config_env(config: Mapping[str, object], environ: Mapping[str, str]) -> dict[str, object]`.
  - Imported only by `src/mcpo/main.py::load_config()` (`main.py:222-242`), before existing `validate_server_config()` and `validate_client_header_forwarding_config()`.
- `mcpo/auth/providers/`
  - `base.py`: `AuthProvider` ABC, `AuthResult`, `ClientInfo`.
  - `env.py`: `EnvAuthProvider` reads `API_KEY`/configured env keys and caches validation outcomes by token hash.
  - `file.py`: `FileAuthProvider` uses watchdog hot reload, reusing patterns from `utils/config_watcher.py:15-171`.
  - `http_callback.py`: `HttpCallbackAuthProvider` POSTs token validation, caches `authenticated` and denial results with TTL.
  - Imported by `utils/auth.py`; replaces `get_verify_api_key()` (`utils/auth.py:19-36`) and `APIKeyMiddleware` (`utils/auth.py:39-101`).
- `mcpo/observability/`
  - `logging.py`: structlog configuration called from `run()` before current `logging.basicConfig()` site (`main.py:771-783`).
  - `health.py`: `/healthz` liveness and `/readyz` readiness routers mounted on the main app near app creation (`main.py:813-837`).
  - `metrics.py`: Prometheus registry, middleware, `/metrics` route; imported only when `MCPO_METRICS_ENABLED=true`.
- `mcpo/reload/` or `mcpo/config/reload.py`
  - Owns config diff, drain state, in-flight tracking, and mount swap.
  - Replaces current `unmount_servers()` no-op route removal (`main.py:361-378`) and wraps `reload_config_handler()` (`main.py:380-490`).
- `mcpo/plugins/`
  - `base.py`: stable `McpoPlugin` ABC.
  - `loader.py`: discovers `entry_points(group="mcpo.plugins")` once at startup.
  - Imported by `run()` during startup (`main.py:739-910`), lifecycle (`main.py:574-737`), request middleware, and reload handler.
- Import edges
  - `main.py` -> `config.expander`, `observability.logging`, `observability.health`, `reload`, `plugins.loader`.
  - `utils/auth.py` -> `auth.providers.base` only; provider factory hides concrete imports.
  - `auth.providers.http_callback` -> `httpx`; no reverse imports into `main.py`.
  - `observability.metrics` observes auth/reload/tool events via typed callbacks, not direct provider internals.

## 4. Wave Plan

### Wave A — P0 fix

**Goal**: Make every dynamically mounted `/<server>/openapi.json` generate successfully under the pinned FastAPI/Pydantic v2 stack.

**Files touched**:
- `src/mcpo/utils/main.py:324-334` for the dynamic `ResponseModel`/`Union[ResponseModel, Any]` bug and `360-394` for error response behavior.
- `src/mcpo/main.py:493-571` where dynamic tool handlers are registered.
- `pyproject.toml:12-16` for FastAPI/Pydantic dependency floors.
- RCA source: `docs/implementation/mcpo-fork-wishlist.md:337-406`.

**New files**:
- `tests/test_openapi_generation.py`
- `.github/workflows/compat-matrix.yml`

**New deps**:
- Change existing pins to `fastapi ~=0.115.12`, `pydantic ~=2.11.0`, `starlette ~=0.46.0`.

**Env flags introduced**: none.

**Tests required**:
- `tests/test_openapi_generation.py`: concurrent regression test FIRST; mount stdio/SSE/streamable-http test apps, issue parallel `GET /probe/openapi.json`, assert 200, JSON-serializable schema, stable second response, and no `PydanticUserError`.
- Matrix regression: Python 3.11/3.12 x FastAPI 0.115.12 x Pydantic 2.11.x; alpha/minor cells allowed to fail only in an allowed-failure job.

**Verification commands**:
```bash
uv run pytest tests/test_openapi_generation.py -q
uv run pytest -q
uv run python -m compileall src
```

**Acceptance criteria**:
- [ ] Regression fails before implementation and passes after `TypeAdapter.rebuild()`.
- [ ] `TypeAdapter.rebuild()` is used with an explicit namespace; no inner-class `ResponseModel` workaround.
- [ ] `GET /<server>/openapi.json` returns 200 twice for each transport.
- [ ] Dependency pins use `~=` and keep Python 3.11 compatibility.

**Dependencies on prior waves**: none.

### Wave B — P4 foundation: structlog + `/healthz`/`/readyz`

**Goal**: Establish observable process/readiness signals before touching reload/auth complexity.

**Files touched**:
- `src/mcpo/main.py:771-783` to replace basic logging setup with structlog configuration.
- `src/mcpo/main.py:813-837` to mount health/readiness routes and middleware.
- `src/mcpo/main.py:574-737` to read per-server connection status for readiness.
- Wishlist observability basis: `docs/implementation/mcpo-fork-wishlist.md:217-250`; drop OTEL per C7.

**New files**:
- `src/mcpo/observability/__init__.py`
- `src/mcpo/observability/logging.py`
- `src/mcpo/observability/health.py`
- `tests/test_observability_health.py`
- `tests/test_structlog_config.py`

**New deps**:
- `structlog ~=24.4.0`

**Env flags introduced**:
- `MCPO_STRUCTLOG_ENABLED`, default `false`, valid `true|false`.
- `MCPO_LOG_FORMAT`, default `console`, valid `console|json`.
- `MCPO_SPLIT_HEALTH_ENABLED`, default `false`, valid `true|false`.

**Tests required**:
- `tests/test_structlog_config.py`: FIRST assert legacy logging unchanged when flag false, then JSON fields when enabled.
- `tests/test_observability_health.py`: `/healthz` returns 200 when process alive; `/readyz` returns 503 when no configured backend is connected and 200 when all enabled backends are ready.

**Verification commands**:
```bash
uv run pytest tests/test_structlog_config.py tests/test_observability_health.py -q
uv run pytest -q
```

**Acceptance criteria**:
- [ ] Existing deployments keep current logging and routes by default.
- [ ] JSON logs include `request_id`, `server.name`, `tool.name`, `transport`, `latency_ms` when available.
- [ ] `/healthz` and `/readyz` exist only when split health flag is enabled.
- [ ] No OpenTelemetry dependency, imports, env handling, or docs are added.

**Dependencies on prior waves**: Wave A.

### Wave C — P3 config expansion

**Goal**: Expand `${VAR}` and `${VAR:-default}` inside local config loads without adding remote config sources.

**Files touched**:
- `src/mcpo/main.py:222-242` to call expansion inside `load_config()` only.
- `src/mcpo/main.py:280-287` because stdio server env merges expanded server env with `os.environ`.
- `src/mcpo/utils/config_watcher.py:101-114` so watched reloads use the same validated load path instead of raw JSON.
- Wishlist P3 source: `docs/implementation/mcpo-fork-wishlist.md:171-214`; explicitly drop `s3://`, signed configs, and `MCPO_CONFIG_URL`.

**New files**:
- `src/mcpo/config/__init__.py`
- `src/mcpo/config/expander.py`
- `tests/test_config_expander.py`

**New deps**: none.

**Env flags introduced**:
- `MCPO_CONFIG_ENV_EXPANSION`, default `false`, valid `true|false`.

**Tests required**:
- `tests/test_config_expander.py`: FIRST assert current literal `${VAR}` behavior when flag false; then assert `${VAR}`, `${VAR:-default}`, nested dict/list expansion, missing-var failure without default, and idempotence across reloads.
- `tests/test_config_expander.py`: ensure values are never logged, only variable names.

**Verification commands**:
```bash
uv run pytest tests/test_config_expander.py -q
uv run pytest -q
```

**Acceptance criteria**:
- [ ] Expansion is limited to `load_config()`; CLI single-server mode is unchanged.
- [ ] No remote URL loader, signature verifier, S3 client, or config polling is introduced.
- [ ] Invalid expansion prevents the new config from replacing the live config.
- [ ] Expanded secrets are not emitted in logs, metrics, exceptions, or readiness output.

**Dependencies on prior waves**: Wave B.

### Wave D — P2 graceful mount/unmount

**Goal**: Replace stale route removal with graceful, in-flight-safe config reload and route swapping.

**Files touched**:
- `src/mcpo/main.py:361-378` to fix `unmount_servers()` so it mutates `main_app.router.routes`, invalidates `openapi_schema`, and closes lifespans.
- `src/mcpo/main.py:380-490` to implement validate-then-drain-then-swap reload.
- `src/mcpo/main.py:901-910` to extend watcher-driven reload entrypoints.
- `src/mcpo/utils/config_watcher.py:15-171` to debounce and trigger graceful recreate.
- Wishlist P2 source: `docs/implementation/mcpo-fork-wishlist.md:122-168`.

**New files**:
- `src/mcpo/config/reload.py`
- `src/mcpo/reload_state.py`
- `tests/test_unmount_servers.py`
- `tests/test_graceful_reload.py`

**New deps**: none; retain existing `watchdog` but change pin to `watchdog ~=4.0.0` to satisfy C3.

**Env flags introduced**:
- `MCPO_LIVE_RELOAD`, default `false`, valid `true|false`.
- `MCPO_DRAIN_TIMEOUT`, default `30`, valid integer seconds `0..300`.

**Tests required**:
- `tests/test_unmount_servers.py`: FIRST prove current `unmount_servers()` leaves `Mount` routes behind and OpenAPI cache stale; after fix assert 404 for removed route and cache reset.
- `tests/test_graceful_reload.py`: in-flight request started on old config completes; new request after swap uses new route; malformed config keeps old routes live.
- `tests/test_graceful_reload.py`: drain timeout path marks old route forced-closed and logs structured failure.

**Verification commands**:
```bash
uv run pytest tests/test_unmount_servers.py tests/test_graceful_reload.py -q
uv run pytest -q
```

**Acceptance criteria**:
- [ ] `main_app.router.routes` no longer contains removed `Mount` entries after reload.
- [ ] `main_app.openapi_schema` and affected sub-app schemas are invalidated on add/remove/update.
- [ ] Watcher reloads do not require container restart.
- [ ] In-flight requests complete unless `MCPO_DRAIN_TIMEOUT` expires.

**Dependencies on prior waves**: Waves B and C.

### Wave E — P1 auth providers: Env -> File -> HttpCallback

**Goal**: Replace both static-comparison auth paths with TTL-cached pluggable auth providers.

**Files touched**:
- `src/mcpo/utils/auth.py:19-36` dependency auth path.
- `src/mcpo/utils/auth.py:39-101` middleware auth path.
- `src/mcpo/main.py:307-310` and `835-837` where strict auth middleware is installed.
- `src/mcpo/main.py:747-749` where `get_verify_api_key(api_key)` is currently constructed.
- Wishlist P1 source: `docs/implementation/mcpo-fork-wishlist.md:74-118`, narrowed by locked scope to auth providers, not key providers or Vault.

**New files**:
- `src/mcpo/auth/__init__.py`
- `src/mcpo/auth/providers/__init__.py`
- `src/mcpo/auth/providers/base.py`
- `src/mcpo/auth/providers/env.py`
- `src/mcpo/auth/providers/file.py`
- `src/mcpo/auth/providers/http_callback.py`
- `src/mcpo/auth/factory.py`
- `tests/auth/test_env_auth_provider.py`
- `tests/auth/test_file_auth_provider.py`
- `tests/auth/test_http_callback_auth_provider.py`
- `tests/auth/test_auth_integration.py`

**New deps**:
- `httpx ~=0.28.0`

**Env flags introduced**:
- `MCPO_AUTH_PROVIDER`, default `legacy`, valid `legacy|env|file|http_callback`.
- `MCPO_AUTH_TTL_SECONDS`, default `60`, valid integer seconds `1..3600`.
- `MCPO_AUTH_FILE`, default unset, valid readable file path when provider is `file`.
- `MCPO_AUTH_FILE_FORMAT`, default `json`, valid `json|env`.
- `MCPO_AUTH_CALLBACK_URL`, default unset, valid HTTP(S) URL when provider is `http_callback`.
- `MCPO_AUTH_CALLBACK_TIMEOUT_MS`, default `500`, valid integer ms `50..5000`.
- `MCPO_AUTH_CALLBACK_RETRIES`, default `1`, valid integer `0..3`.

**Tests required**:
- `tests/auth/test_auth_integration.py`: FIRST assert dependency and middleware paths currently diverge only by code path; after refactor both call the same provider and return consistent 401/403 behavior.
- `tests/auth/test_env_auth_provider.py`: validates bearer/basic tokens via env provider and TTL cache reuse.
- `tests/auth/test_file_auth_provider.py`: watchdog reload accepts new file token without restart and rejects removed token after TTL.
- `tests/auth/test_http_callback_auth_provider.py`: request/response contract, timeout, retry count, fail-closed, and cache TTL override from server response.

**Verification commands**:
```bash
uv run pytest tests/auth -q
uv run pytest -q
```

**Acceptance criteria**:
- [ ] `token != api_key` and `password != self.api_key` static comparisons are removed from hot auth paths.
- [ ] Provider validation results are cached by token hash with TTL; no per-request provider allocation.
- [ ] File provider hot-reloads using watchdog without restarting MCPO.
- [ ] Http callback fails closed on network, timeout, invalid JSON, and 5xx responses.

**Dependencies on prior waves**: Wave D.

### Wave F — P4 Prometheus metrics

**Goal**: Add opt-in Prometheus counters, histograms, and gauges for requests, OpenAPI generation, auth, reload, and sessions.

**Files touched**:
- `src/mcpo/main.py:493-571` for OpenAPI/tool-route instrumentation hooks.
- `src/mcpo/utils/main.py:332-394` and `396-449` for tool invocation success/failure timing.
- `src/mcpo/main.py:717-737` for active session gauges.
- `src/mcpo/utils/auth.py:19-101` for auth failure counters through provider result reasons.
- Wishlist metric list: `docs/implementation/mcpo-fork-wishlist.md:223-234`; exclude OTEL lines `235-236`.

**New files**:
- `src/mcpo/observability/metrics.py`
- `tests/test_prometheus_metrics.py`

**New deps**:
- `prometheus-client ~=0.20.0`

**Env flags introduced**:
- `MCPO_METRICS_ENABLED`, default `false`, valid `true|false`.
- `MCPO_METRICS_PATH`, default `/metrics`, valid absolute route path.

**Tests required**:
- `tests/test_prometheus_metrics.py`: FIRST assert `/metrics` 404 when flag false; when true assert Prometheus text format and increments for tool success, tool failure, OpenAPI failure, auth failure, reload failure, and active session gauge.

**Verification commands**:
```bash
uv run pytest tests/test_prometheus_metrics.py -q
uv run pytest -q
```

**Acceptance criteria**:
- [ ] `/metrics` is absent by default and enabled only by flag.
- [ ] Required series exist: `mcpo_request_total`, `mcpo_request_duration_seconds`, `mcpo_openapi_generation_failures_total`, `mcpo_mcp_reconnects_total`, `mcpo_auth_failures_total`, `mcpo_active_sessions`.
- [ ] Label cardinality is bounded to `tool`, `server`, `status`, `provider`, `reason`, `transport`.
- [ ] No OpenTelemetry package or code exists.

**Dependencies on prior waves**: Waves B, D, and E.

### Wave G — P5 plugin system

**Goal**: Provide a stable external plugin surface discovered at startup through `mcpo.plugins` entry points.

**Files touched**:
- `src/mcpo/main.py:739-910` to discover and initialize plugins at startup.
- `src/mcpo/main.py:574-737` for plugin startup/shutdown lifecycle calls.
- `src/mcpo/main.py:380-490` for `on_config_reload` hooks.
- `src/mcpo/utils/main.py:332-394` and `396-449` for `on_request` hooks around tool requests.
- Wishlist P5 source: `docs/implementation/mcpo-fork-wishlist.md:254-298`, replacing in-fork Caeleste integrations with external plugins per C8.

**New files**:
- `src/mcpo/plugins/__init__.py`
- `src/mcpo/plugins/base.py`
- `src/mcpo/plugins/loader.py`
- `tests/plugins/test_plugin_abc.py`
- `tests/plugins/test_plugin_loader.py`
- `tests/plugins/test_plugin_lifecycle.py`

**New deps**: none; use `importlib.metadata` from stdlib.

**Env flags introduced**:
- `MCPO_PLUGINS_ENABLED`, default `false`, valid `true|false`.
- `MCPO_PLUGIN_ALLOWLIST`, default empty, valid comma-separated entry point names; empty means all discovered when enabled.

**Tests required**:
- `tests/plugins/test_plugin_loader.py`: FIRST assert plugins are not loaded when flag false; when true, fake entry point is loaded once at startup.
- `tests/plugins/test_plugin_lifecycle.py`: startup, shutdown, request, and config reload hooks receive typed contexts and failures are isolated/logged without crashing MCPO unless plugin marks itself required.
- `tests/plugins/test_plugin_abc.py`: ABC signatures are stable and type-checkable.

**Verification commands**:
```bash
uv run pytest tests/plugins -q
uv run pytest -q
```

**Acceptance criteria**:
- [ ] Entry point group is exactly `mcpo.plugins`.
- [ ] No `src/mcpo/integrations/` package is added.
- [ ] Plugins live outside this repo and are discovered only at startup.
- [ ] Plugin failures are observable and isolated according to the ABC contract.

**Dependencies on prior waves**: Waves B, D, E, and F.

## 5. Wave Ordering & Rationale

1. **Wave A: P0 fix** — first because the RCA traceback (`mcpo-fork-wishlist.md:337-406`) blocks OpenAPI discovery and production health.
2. **Wave B: P4 foundation (structlog + `/healthz`/`/readyz`)** — gives immediate liveness/readiness signals before larger lifecycle changes.
3. **Wave C: P3 config expansion** — makes config values reload-safe before route reconciliation uses them.
4. **Wave D: P2 graceful mount/unmount** — fixes broken route removal (`main.py:361-378`) and provides the core reload protocol.
5. **Wave E: P1 auth providers (Env -> File -> HttpCallback)** — builds on reload/watchdog and replaces both static auth paths (`utils/auth.py:19-36`, `39-101`).
6. **Wave F: P4 Prometheus metrics** — instruments the now-stable health, reload, auth, and tool paths.
7. **Wave G: P5 plugin system** — last because plugins need stable lifecycle, auth, metrics, and reload hook semantics.

## 6. Plugin ABC contract (P5)

```python
from abc import ABC
from collections.abc import Mapping
from typing import Protocol

class RequestContext(Protocol):
    request_id: str
    server_name: str | None
    tool_name: str | None
    principal: str | None

class ConfigReloadContext(Protocol):
    added: tuple[str, ...]
    removed: tuple[str, ...]
    updated: tuple[str, ...]
    version_hash: str

class McpoPlugin(ABC):
    name: str
    required: bool = False

    async def on_startup(self, app: object) -> None: ...
    async def on_shutdown(self, app: object) -> None: ...
    async def on_request(self, context: RequestContext) -> None: ...
    async def on_config_reload(self, context: ConfigReloadContext) -> None: ...
```

Entry point group: `mcpo.plugins`. Discovery happens once during startup when `MCPO_PLUGINS_ENABLED=true`; loaded plugin objects are retained in app state and reused for hooks.

Minimal external plugin example:

```python
from mcpo.plugins.base import McpoPlugin, RequestContext

class AuditPlugin(McpoPlugin):
    name = "audit"

    async def on_startup(self, app: object) -> None:
        return None

    async def on_shutdown(self, app: object) -> None:
        return None

    async def on_request(self, context: RequestContext) -> None:
        print(context.request_id, context.server_name, context.tool_name)

    async def on_config_reload(self, context: object) -> None:
        return None
```

## 7. HttpCallbackAuthProvider contract (P1)

- Provider selected by `MCPO_AUTH_PROVIDER=http_callback` and configured by `MCPO_AUTH_CALLBACK_URL`.
- Request: `POST <url>` with JSON body `{"token": "<raw bearer/basic password>", "client_info": {"ip": "<client-ip>", "user_agent": "<ua>", "method": "<http-method>", "path": "<path>"}}`.
- Response: `{"authenticated": true, "principal": "alice", "ttl_seconds": 60}` or `{"authenticated": false, "ttl_seconds": 10}`.
- Timeout: `MCPO_AUTH_CALLBACK_TIMEOUT_MS`, default 500 ms.
- Retry policy: retry only transport errors and HTTP 502/503/504, up to `MCPO_AUTH_CALLBACK_RETRIES` with bounded exponential backoff and jitter; do not retry 4xx.
- Cache: cache by SHA-256 token hash plus auth scheme; positive TTL from `ttl_seconds` when present, otherwise `MCPO_AUTH_TTL_SECONDS`; negative results cache for the lower of response `ttl_seconds` or 10 seconds.
- Failure mode: fail closed. Network errors, timeout, invalid JSON, missing `authenticated`, 5xx after retries, and unsupported response types return unauthenticated and increment auth failure metrics when Wave F is enabled.

## 8. Graceful reload protocol (P2/C6)

Exact sequence:

1. Detect change through `ConfigWatcher` (`utils/config_watcher.py:81-114`) or admin-triggered reload when `MCPO_LIVE_RELOAD=true`.
2. Load through `load_config()` (`main.py:222-242`) so env expansion and validation happen before touching live routes.
3. Diff old/new `mcpServers` using the existing add/remove/update basis in `reload_config_handler()` (`main.py:386-420`).
4. Mark removed/updated routes as draining; middleware increments in-flight counters per route and sends new requests for draining routes to the new config once mounted, or 503 if no replacement exists yet.
5. Wait up to `MCPO_DRAIN_TIMEOUT` seconds, default 30, for in-flight requests on draining routes to reach zero.
6. On success, unmount old routes by mutating `main_app.router.routes`, close stored lifespan/session managers, and invalidate OpenAPI caches.
7. Mount new/updated sub-apps using `create_sub_app()` (`main.py:254-329`), enter lifespans, and mark route states `connecting -> healthy|degraded|failed`.
8. Commit `main_app.state.config_data`, route registry, readiness state, and plugin `on_config_reload` notifications.

Timeout failure mode: if the drain timeout expires, log a structured `reload_drain_timeout` event with route names and in-flight counts, force-close old lifespan/session managers, complete the swap to satisfy C6, return 202/degraded for admin reloads, and expose the route as degraded on `/readyz` until the new backend proves healthy.

## 9. Risk Register

| Risk | Wave | Mitigation |
| --- | --- | --- |
| P0 reproducer is flaky because OpenAPI generation is lazy. | A | Use concurrent first-hit requests and assert both status and stable schema on repeated calls. |
| `TypeAdapter.rebuild()` namespace is wrong under Python 3.11/3.12 differences. | A | Matrix both Python versions and pin FastAPI/Pydantic with `~=`. |
| Structured logging changes uvicorn access log behavior unexpectedly. | B | Gate with `MCPO_STRUCTLOG_ENABLED=false` default and snapshot legacy logging. |
| Readiness probes become too strict and cause restarts during partial backend outage. | B | `/healthz` stays process-only; `/readyz` is opt-in and route-aware. |
| Env expansion leaks secrets in exceptions or logs. | C | Track variable names only and redact values at expansion boundaries. |
| Env expansion mutates config in place and breaks rollback. | C | Return a deep-copied expanded config and validate before swap. |
| Route swap races with incoming requests. | D | Central route registry, draining state, per-route in-flight counters, and atomic commit after new mount succeeds. |
| Lifespan cleanup leaves MCP subprocesses/sessions alive. | D | Store session managers and lifespan contexts explicitly; assert closure in reload tests. |
| Auth callback latency harms hot path. | E | TTL cache by token hash, small timeout, bounded retries, and no provider allocation per request. |
| File auth reload accepts partial writes. | E | Watch atomic move/create events and parse into a new snapshot before replacing active credentials. |
| Metrics labels explode cardinality. | F | Fixed label set and route/tool names only from configured registry. |
| Plugin failures destabilize core request handling. | G | Isolate hook exceptions, log/metric them, and only fail startup for `required=True` startup failures. |

## 10. Open Questions

none

## 11. Out of Scope

- Vault providers or `hvac`.
- OpenTelemetry traces, exporters, env flags, or dependencies.
- `s3://` config loading.
- Signed configs or detached signature verification.
- `MCPO_CONFIG_URL` or remote config polling.
- In-fork `integrations/` modules, including any Caeleste-specific adapter package.
