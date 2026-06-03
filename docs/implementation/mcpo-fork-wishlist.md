# MCPO Fork Wishlist for Caeleste Integration

> **Status**: Wave 6 task 6.J expansion. **Docs-only.** No MCPO source changes in this wave (constraint C6 from `agentic-mcp-tools/.omo/plans/full-sweep-hyperplan.md`).
>
> **Scope**: Concrete proposals (problem → proposal → API sketch → test strategy → rollout/back-out) for each priority, plus a root-cause-analysis appendix capturing the verbatim production traceback that motivated P0.

## Problem statement

Caeleste uses MCPO as a long-lived OpenAPI gateway in front of multiple lifecycle-managed MCP services. The upstream model assumes mostly static process startup, static auth configuration, and route discovery through generated FastAPI schemas. Caeleste needs MCPO to behave like a control-plane participant: hot route changes, dynamic secrets, observable health, and predictable schema generation across FastAPI/Pydantic upgrades.

Currently `mcpo-gateway` is `Up (unhealthy)` in production because `GET /<server>/openapi.json` raises a `PydanticUserError` on dynamically-generated `Annotated[Union[ResponseModel, Any], ...]` response annotations (see RCA appendix). This blocks tool discovery for every MCP backend mounted under MCPO and is the P0 trigger for this wishlist.

---

## P0 — Compatibility hardening

### Problem

`get_tool_handler` in `src/mcpo/utils/main.py` synthesizes a FastAPI route whose `response_model` is `Annotated[Union[ResponseModel, Any], Field(...)]`, where `ResponseModel` is a dynamically created Pydantic class declared inside the same function. When FastAPI calls `get_openapi()`, Pydantic's `TypeAdapter` for that annotation is constructed but never `rebuild()`-ed; the forward reference to `ResponseModel` remains unresolved at the point `generate_definitions()` walks the schema, and Pydantic raises `PydanticUserError: ... is not fully defined`. The error surfaces only on the first `/openapi.json` request after server mount, returning HTTP 500 and tripping `healthcheck`'s `curl /docs` probe via cascading failure.

The bug only reproduces on `pydantic>=2.11` with `fastapi>=0.115`; older minor combos eagerly resolved the forward ref during route registration.

### Proposal

1. **Pin compatible versions in `pyproject.toml`**:
   ```toml
   fastapi = "==0.115.12"
   pydantic = "~=2.11.0"
   starlette = "~=0.46.0"
   ```
   Lock the patch range so dependabot can pick up patch bumps but not minor bumps without a CI matrix run.

2. **Eliminate the forward-ref annotation in `get_tool_handler`**. Two equally acceptable shapes:
   - **Option A (preferred)**: drop the `Union[ResponseModel, Any]` entirely. Return `ResponseModel` directly as `response_model` and let MCP tool errors surface as `HTTPException` from the exception translator (see P5). This produces cleaner OpenAPI schemas anyway.
   - **Option B**: keep the union but materialize it after class creation:
     ```python
     ResponseUnion = Union[ResponseModel, Any]
     adapter = TypeAdapter(ResponseUnion)
     adapter.rebuild(_types_namespace={"ResponseModel": ResponseModel})
     ```
     Then pass `response_model=ResponseUnion`.

3. **Regression test** (new, `tests/test_openapi_generation.py`):
   ```python
   @pytest.mark.parametrize("transport", ["stdio", "sse", "streamable_http"])
   async def test_openapi_generation_after_dynamic_mount(transport, mcpo_app):
       await mcpo_app.mount_server(name="probe", transport=transport, ...)
       resp = await client.get("/probe/openapi.json")
       assert resp.status_code == 200
       schema = resp.json()
       assert "components" in schema and "paths" in schema
       # Schema is JSON-serializable and stable across two calls
       assert resp.json() == (await client.get("/probe/openapi.json")).json()
   ```
   Test MUST fail on `pydantic==2.11.x` against current `main` and pass after the fix.

4. **CI matrix** (`.github/workflows/compat-matrix.yml`):
   ```yaml
   strategy:
     matrix:
       python: ["3.11", "3.12"]
       fastapi: ["0.115.12", "0.116.0"]
       pydantic: ["2.11.7", "2.12.0a1"]
   ```
   Matrix gates image publish. A failing cell blocks the release.

### Rollout / back-out

- **Rollout**: merge fix → CI matrix green → publish image → caeleste pins `mcpo:<sha>` and restarts `mcpo-gateway`.
- **Back-out**: revert to previous image tag in `agentic-mcp-tools/docker-compose.yml`; no data migration.

---

## P1 — Dynamic key / secret provider

### Problem

MCPO reads `API_KEY` and per-server secrets at process start from CLI flags or environment. Caeleste rotates the operator API key and per-backend credentials independently of the gateway process. A key rotation today requires a full `docker compose up -d mcpo-gateway` restart, which drops every active MCP session, invalidates SSE streams, and burns the OpenAPI cache.

### Proposal

Introduce a `KeyProvider` ABC in `src/mcpo/auth/providers.py`:

```python
class KeyProvider(ABC):
    @abstractmethod
    async def resolve(self, key_name: str) -> str | None: ...

    @abstractmethod
    async def rotate(self, key_name: str) -> None:
        """Force a re-fetch; providers may no-op."""

    def subscribe(self, callback: Callable[[str], Awaitable[None]]) -> CancelHandle:
        """Optional. Notify when a key changes externally."""
```

Built-in implementations:

- `EnvKeyProvider(prefix="MCPO_KEY_")` — re-reads `os.environ` on every `resolve()` call.
- `FileKeyProvider(path, format="json"|"env")` — watches the file via `watchfiles`; debounced reload.
- `HttpCallbackKeyProvider(url, auth_header, ttl=60)` — caches per-key with TTL; supports ETag.
- `VaultKeyProvider(addr, role, mount)` — uses `hvac`; handles token renewal.

Auth middleware accepts a `key_provider:` kwarg and a `grace_window: timedelta = 5min`. During rotation, both old and new keys validate; after `grace_window` expires only new key works. Add `/admin/auth-status` (admin-only) returning provider type, last refresh timestamp, current key version, and validation-failure counters.

### Caeleste integration

`HttpCallbackKeyProvider` points at `http://mcp-config-ui:3000/api/management/api-keys/resolve` (handler from `agentic-mcp-tools` task 6.C). Caeleste pushes a webhook on key revoke that calls `await provider.rotate("mcpo.admin")`.

### Test strategy

- Unit: each built-in provider's `resolve`/`rotate` cycle with mocked clock/env/HTTP.
- Integration: rotate key mid-request; verify in-flight request completes with old key, next request fails with old key after grace window.

### Rollout / back-out

- **Rollout**: add providers behind `MCPO_KEY_PROVIDER=env|file|http|vault` env. Default remains `env` (current behavior). No API contract change for existing deployments.
- **Back-out**: unset `MCPO_KEY_PROVIDER` — provider falls back to the legacy static reader.

---

## P2 — Live route updates

### Problem

`unmount_servers()` removes routes from the route table dict but does NOT mutate `main_app.router.routes` (the live Starlette list). Stale `Mount` entries linger; `/server/docs` returns a working UI for a server that has been disabled. `main_app.openapi_schema` is also cached and never invalidated on route changes, so `GET /openapi.json` continues to advertise the removed backend until the process restarts.

### Proposal

1. **Fix `unmount_servers()`** in `src/mcpo/main.py`:
   ```python
   def unmount_servers(main_app: FastAPI, target_path: str) -> None:
       main_app.router.routes = [
           r for r in main_app.router.routes
           if not (isinstance(r, Mount) and r.path == target_path)
       ]
       main_app.openapi_schema = None  # invalidate cache
       # also: clear lifespan cm, close MCP session, evict from registry
   ```

2. **Add `POST /admin/reload`** (admin-scope only) that re-reads config and reconciles the route table delta (mounts, unmounts, updates).

3. **Add `MCPO_CONFIG_WATCH=true`** mode using `watchfiles` against `config.json`, debounced 1s, with atomic validate-then-swap.

4. **Per-route lifecycle states** (`configured | connecting | healthy | degraded | disabled | failed`) exposed via `/admin/routes` (Caeleste consumes this in dashboard task 6.H mapping).

### API sketch

```http
POST /admin/reload
Authorization: Bearer <admin-key>
Content-Type: application/json
{ "dry_run": false }

200 OK
{ "added": ["new-srv"], "removed": ["old-srv"], "updated": ["changed-srv"], "schema_invalidated": true }
```

### Test strategy

- Unit: `unmount_servers()` removes Mount AND clears openapi cache.
- Integration: mount → call `/srv/openapi.json` (200) → unmount → call same URL (404) → mount different srv at same path → call (200, new schema). Verify no schema bleed.

### Rollout / back-out

- **Rollout**: ship behind `MCPO_LIVE_RELOAD=true` (default off). Caeleste opts in.
- **Back-out**: unset flag; reload endpoint returns 501.

---

## P3 — Env-driven config reload

### Problem

`config.json` is loaded once at startup. Env-var references (e.g., `"env": {"OPENAI_API_KEY": "${OPENAI_API_KEY}"}`) are expanded at load time and never refreshed; rotating `OPENAI_API_KEY` requires a restart. Caeleste also wants to drive config from a remote signed source.

### Proposal

Add `MCPO_CONFIG_URL` accepting `file://`, `http(s)://`, `s3://` (via boto3 extras). Poll behavior:

- HTTP/HTTPS: respect `ETag` and `Last-Modified`; poll interval `MCPO_CONFIG_POLL_SECONDS` (default 30, min 5).
- File: `watchfiles`-driven (no polling).
- Always re-expand env vars on each reload.

**Signed config** (optional): if `MCPO_CONFIG_PUBKEY` (Ed25519, hex) is set, fetched config MUST come with a detached signature header (`X-MCPO-Config-Signature: <base64>`) or sidecar file (`config.json.sig`). Reject unsigned/invalid-sig configs with structured log + `config_reload_failed_total{reason="signature"}` metric.

**Atomic reload**: validate the new config against the schema in-memory, then swap. Failure → keep current config, emit `config_reload_failed_total{reason="schema"}` + `/health` reports `config.last_load_status="failed"` with reason.

### API sketch

```http
GET /admin/config
200 OK
{
  "version_hash": "sha256:abc123...",
  "source": "https://config.caeleste.io/mcpo/prod.json",
  "loaded_at": "2026-06-02T20:11:00Z",
  "last_check_at": "2026-06-02T20:14:30Z",
  "last_check_status": "unchanged",
  "expanded_env_keys": ["OPENAI_API_KEY", "ANTHROPIC_API_KEY"]  # names only, never values
}
```

### Test strategy

- Unit: env-expansion idempotent across reloads with changed env.
- Unit: signed-config accept/reject paths.
- Integration: rotate `OPENAI_API_KEY` env → wait one poll cycle → next tool invocation uses new key.

### Rollout / back-out

- **Rollout**: existing `--config <file>` keeps working; `MCPO_CONFIG_URL` is opt-in.
- **Back-out**: unset env, restart.

---

## P4 — Observability

### Problem

MCPO logs are unstructured prints. No metrics endpoint. No traces. When `mcpo-gateway` goes unhealthy in production, the only diagnostic is `docker logs`, which is exactly how the P0 traceback was discovered.

### Proposal

1. **Structured logs via `structlog`**: every log line carries `request_id`, `tool.name`, `server.name`, `session.id`, `transport`, `latency_ms`. Output JSON in prod, pretty in dev (`MCPO_LOG_FORMAT=json|console`).

2. **Prometheus `/metrics`** (gated by `MCPO_METRICS_ENABLED=true`):
   - `mcpo_request_total{tool,server,status}` (counter)
   - `mcpo_request_duration_seconds{tool,server}` (histogram, default buckets)
   - `mcpo_openapi_generation_failures_total{server}` (counter — would have caught P0 immediately)
   - `mcpo_mcp_reconnects_total{server,transport}` (counter)
   - `mcpo_auth_failures_total{provider,reason}` (counter)
   - `mcpo_active_sessions{server}` (gauge)

3. **OpenTelemetry traces** around `mount_server`, `list_tools`, `get_openapi`, `call_tool`. Span attributes: `tool.name`, `server.name`, `mcpo.request_id`, `mcp.session_id`. Exporter via OTEL standard env (`OTEL_EXPORTER_OTLP_ENDPOINT`).

4. **Split `/health`** into:
   - `/health` — process liveness (always 200 if alive).
   - `/health/routes` — per-route readiness; 200 only if all routes healthy.
   - `/health/schema` — 200 only if every mounted server's `openapi.json` generates without error. This single endpoint would have surfaced P0 to the Caeleste dashboard immediately.

### Test strategy

- Unit: metric increments on simulated success/failure paths.
- Integration: tracer spans recorded via in-memory exporter for one full tool-call cycle.

### Rollout / back-out

- **Rollout**: all features default-off behind env flags. Caeleste turns them on per-environment.
- **Back-out**: unset flags.

---

## P5 — Caeleste integration adapter

### Problem

Caeleste wants MCPO to be a first-class control-plane participant: seed-managed admin key, lifecycle-aware health, request-logger compatibility. Today the integration is bespoke (compose env-var wiring + manual key rotation + curl-based health probes).

### Proposal

A thin **integration adapter module** (`src/mcpo/integrations/caeleste.py`, off by default, enabled via `MCPO_INTEGRATION=caeleste`) that:

1. **Seed-injected admin key**: on startup, looks for `MCPO_ADMIN_KEY` (provisioned by `agentic-mcp-tools/scripts/setup/seed_config_db.py` and exported into the container via the seed flow extended in task 6.E). If present, registers it as the bootstrap admin key with scopes `["mcpo.admin"]`.

2. **Lifecycle-aware `/api/health` mirror** that returns the same DTO shape consumed by Caeleste's dashboard (`config-ui/src/lib/lifecycle.ts::ManagedServiceView`):
   ```json
   {
     "kind": "mcp",
     "id": "<server-name>",
     "lifecycle": "configured|connecting|healthy|degraded|disabled|failed",
     "request_logging": { "enabled": true, "last_events": [...] } | null,
     "openapi_status": "ready|generating|failed",
     "last_reconnect_at": "2026-06-02T..."
   }
   ```
   `null` for `request_logging` when the backend opted out — Caeleste's Logger panel gating (task 6.G) keys off this exact `null` to hide the panel.

3. **Request-logger compatibility**: optional middleware that captures inbound MCP `call_tool` requests (method, args hash, latency, status) into a ring buffer exposed at `GET /admin/request-log?server=<name>&limit=50`. DTO matches the existing `request_logging` shape in `agentic-mcp-tools` so the dashboard renders without translation.

4. **Generic interface**: the adapter is a thin shim over P1/P2/P3/P4 primitives. Other stacks can implement their own `src/mcpo/integrations/<name>.py` against the same `IntegrationHost` protocol:
   ```python
   class IntegrationHost(Protocol):
       def register_admin_key(self, key: str, scopes: list[str]) -> None: ...
       def health_dto(self) -> dict: ...
       def request_logger(self) -> RingBuffer | None: ...
   ```

### Test strategy

- Unit: DTO shape parity with Caeleste's TypeScript `ManagedServiceView` (snapshot test against a fixture JSON copied from `agentic-mcp-tools`).
- Integration: spin up MCPO with `MCPO_INTEGRATION=caeleste`, hit `/health/routes`, assert response matches the Caeleste consumer's parser.

### Rollout / back-out

- **Rollout**: off by default. Caeleste enables via env.
- **Back-out**: unset `MCPO_INTEGRATION`; standard endpoints unchanged.

---

## Non-goals (Wave 6 explicit)

- **This wave does NOT modify MCPO source.** Every proposal above is a wishlist item to be implemented in a future MCPO PR, not in the current `agentic-mcp-tools` Wave 6.
- This wave does NOT introduce a Caeleste-MCPO RPC channel.
- This wave does NOT pin MCPO to a specific Caeleste version; integration adapter must remain optional.
- This wave does NOT address MCPO's stdio-transport reconnection semantics (separate ticket).

---

## Suggested implementation sequence (for the future MCPO PR series)

1. **P0** — unblocks production. Merge first, image bump, Caeleste pins new tag.
2. **P4** split-health + `openapi_generation_failures_total` metric — gives Caeleste dashboard a real signal instead of relying on `Up (unhealthy)` heuristics.
3. **P2** live route updates — enables Caeleste's dynamic config flow without restart.
4. **P3** config reload — pairs with P2 for full hot-reload.
5. **P1** key provider — pairs with `agentic-mcp-tools` task 6.C (management API keys UI).
6. **P5** integration adapter — last; depends on P1+P2+P4 being in place.

---

## Acceptance tests (for the future MCPO PRs)

- `GET /<srv>/openapi.json` returns 200 with stable schema across two calls, on `pydantic==2.11.x` (P0).
- Removing a route from config → `<srv>/openapi.json` returns 404 within one poll cycle, MCP session closed (P2).
- Rotating admin key via `POST /admin/keys/<id>/rotate` → old key valid for grace window, then rejected; in-flight requests succeed (P1).
- Reload with malformed config keeps old config live, logs `config_reload_failed_total{reason="schema"}` (P3).
- One server with broken schema → `/health` 200, `/health/schema` 503 with that server flagged; other servers unaffected (P4 + degrade-per-route).
- `MCPO_INTEGRATION=caeleste` → `/health/routes` JSON parses with Caeleste's `ManagedServiceView` TS type (P5).

---

## Appendix A — Root-cause analysis (verbatim production traceback)

The following traceback is captured verbatim from `docker logs mcpo-gateway` on the production host `192.168.50.150` (podman-as-docker), on 2026-06-02, and is the direct motivation for the P0 priority above. Saved alongside this doc at `agentic-mcp-tools/.omo/evidence/wave-6/mcpo-gateway-traceback.log`.

```
INFO:     127.0.0.1:55620 - "GET /contract/openapi.json HTTP/1.1" 500 Internal Server Error
ERROR:    Exception in ASGI application
Traceback (most recent call last):
  File "/usr/local/lib/python3.12/site-packages/uvicorn/protocols/http/h11_impl.py", line 415, in run_asgi
    result = await app(  # type: ignore[func-returns-value]
             ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/usr/local/lib/python3.12/site-packages/uvicorn/middleware/proxy_headers.py", line 63, in __call__
    return await self.app(scope, receive, send)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/usr/local/lib/python3.12/site-packages/fastapi/applications.py", line 1159, in __call__
    await super().__call__(scope, receive, send)
  File "/usr/local/lib/python3.12/site-packages/starlette/applications.py", line 90, in __call__
    await self.middleware_stack(scope, receive, send)
  File "/usr/local/lib/python3.12/site-packages/starlette/middleware/errors.py", line 186, in __call__
    raise exc
  File "/usr/local/lib/python3.12/site-packages/starlette/middleware/errors.py", line 164, in __call__
    await self.app(scope, receive, _send)
  File "/usr/local/lib/python3.12/site-packages/starlette/middleware/cors.py", line 88, in __call__
    await self.app(scope, receive, send)
  File "/usr/local/lib/python3.12/site-packages/starlette/middleware/exceptions.py", line 63, in __call__
    await wrap_app_handling_exceptions(self.app, conn)(scope, receive, send)
  File "/usr/local/lib/python3.12/site-packages/starlette/_exception_handler.py", line 53, in wrapped_app
    raise exc
  File "/usr/local/lib/python3.12/site-packages/starlette/_exception_handler.py", line 42, in wrapped_app
    await app(scope, receive, sender)
  File "/usr/local/lib/python3.12/site-packages/fastapi/middleware/asyncexitstack.py", line 18, in __call__
    await self.app(scope, receive, send)
  File "/usr/local/lib/python3.12/site-packages/starlette/routing.py", line 660, in __call__
    await self.middleware_stack(scope, receive, send)
  File "/usr/local/lib/python3.12/site-packages/starlette/routing.py", line 680, in app
    await route.handle(scope, receive, send)
  File "/usr/local/lib/python3.12/site-packages/starlette/routing.py", line 448, in handle
    await self.app(scope, receive, send)
  File "/usr/local/lib/python3.12/site-packages/fastapi/applications.py", line 1159, in __call__
    await super().__call__(scope, receive, send)
  File "/usr/local/lib/python3.12/site-packages/starlette/applications.py", line 90, in __call__
    await self.middleware_stack(scope, receive, send)
  File "/usr/local/lib/python3.12/site-packages/starlette/routing.py", line 276, in handle
    await self.app(scope, receive, send)
  File "/usr/local/lib/python3.12/site-packages/starlette/routing.py", line 64, in app
    await wrap_app_handling_exceptions(app, request)(scope, receive, send)
  File "/usr/local/lib/python3.12/site-packages/starlette/routing.py", line 61, in app
    response = await f(request)
               ^^^^^^^^^^^^^^^^
  File "/usr/local/lib/python3.12/site-packages/fastapi/applications.py", line 1106, in openapi
    schema = self.openapi()
             ^^^^^^^^^^^^^^
  File "/usr/local/lib/python3.12/site-packages/fastapi/applications.py", line 1083, in openapi
    self.openapi_schema = get_openapi(
                          ^^^^^^^^^^^^
  File "/usr/local/lib/python3.12/site-packages/fastapi/openapi/utils.py", line 552, in get_openapi
    field_mapping, definitions = get_definitions(
                                 ^^^^^^^^^^^^^^^^
  File "/usr/local/lib/python3.12/site-packages/fastapi/_compat/v2.py", line 336, in get_definitions
    field_mapping, definitions = schema_generator.generate_definitions(inputs=inputs)
                                 ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/usr/local/lib/python3.12/site-packages/pydantic/json_schema.py", line 386, in generate_definitions
    self.generate_inner(schema)
  File "/usr/local/lib/python3.12/site-packages/pydantic/json_schema.py", line 466, in generate_inner
    if 'ref' in schema:
       ^^^^^^^^^^^^^^^
  File "<frozen _collections_abc>", line 813, in __contains__
  File "/usr/local/lib/python3.12/site-packages/pydantic/_internal/_mock_val_ser.py", line 41, in __getitem__
    return self._get_built().__getitem__(key)
           ^^^^^^^^^^^^^^^^^
  File "/usr/local/lib/python3.12/site-packages/pydantic/_internal/_mock_val_ser.py", line 58, in _get_built
    raise PydanticUserError(self._error_message, code=self._code)
pydantic.errors.PydanticUserError: `TypeAdapter[typing.Annotated[ForwardRef('Union[ResponseModel, Any]'), FieldInfo(annotation=NoneType, required=True)]]` is not fully defined; you should define `typing.Annotated[ForwardRef('Union[ResponseModel, Any]'), FieldInfo(annotation=NoneType, required=True)]` and all referenced types, then call `.rebuild()` on the instance.

For further information visit https://errors.pydantic.dev/2.13/u/class-not-fully-defined
```

### Root-cause summary

- **Symptom**: `GET /<server>/openapi.json` → HTTP 500 on every mounted MCP server; healthcheck eventually trips `Up (unhealthy)`.
- **Trigger**: `pydantic>=2.11` no longer eagerly resolves forward refs inside `Annotated[Union[...], Field(...)]` constructed at route-registration time.
- **Mechanism**: FastAPI's `_compat/v2.py::get_definitions` walks every route's response model. When it reaches the unresolved `TypeAdapter[Annotated[ForwardRef('Union[ResponseModel, Any]'), ...]]`, Pydantic's mock validator/serializer raises `PydanticUserError`.
- **Fix locus**: `src/mcpo/utils/main.py::get_tool_handler` (option A — drop the union — recommended; see P0 proposal).
- **Prevention**: P0 CI matrix gates image publish on the exact pinned matrix; P4 `openapi_generation_failures_total` metric catches regressions instantly in any prod environment with Prometheus scraping.
