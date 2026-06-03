# Explanation: fork rationale

Why this fork exists, what it changes relative to upstream, and why each decision was made.

---

## Why fork at all

Upstream `open-webui/mcpo` is designed for simple, mostly-static deployments: start the process, point it at one or more MCP servers, and leave it running. That model works well for personal tooling and demos.

Caeleste uses mcpo as a long-lived control-plane gateway in a production Docker stack. That context introduces requirements upstream has no reason to address:

- **Observable health**: when `mcpo-gateway` reports `Up (unhealthy)` in Docker, the only diagnostic is `docker logs`. There are no structured log fields, no health probe that distinguishes liveness from readiness, and no metrics to alert on.
- **Dynamic secrets**: the operator API key and per-backend credentials rotate independently of the gateway process. A rotation today requires a full container restart, which drops every active MCP session.
- **Route hot-reload**: adding or removing an MCP server in `config.json` requires a restart. The existing `unmount_servers()` function leaves stale `Mount` entries in `main_app.router.routes` and never invalidates the OpenAPI cache.
- **Stability across upgrades**: the production P0 incident was a `PydanticUserError` raised by Pydantic ≥2.11 on every `GET /<server>/openapi.json` request, causing a complete gateway outage. Upstream had no CI matrix guarding the FastAPI/Pydantic version matrix.

Rather than maintaining a growing pile of patches on top of upstream — which would require rebasing against an active upstream that has different goals — the decision was made to create a permanent fork.

---

## Permanent fork, not a PR series

The fork is **never merged back upstream** (constraint C1). This is an intentional choice:

- Upstream targets simplicity; many of these features (Prometheus, auth providers, plugin hooks) would be rejected or redesigned beyond recognition.
- A permanent fork allows aggressive refactors and dependency changes without upstream-compat constraints.
- Caeleste pins a specific image SHA, not `latest`, so upstream churn has no effect.

---

## All features default off

Every new feature is gated by a `MCPO_*` env flag that defaults to `false` (constraint C2). An existing deployment that upgrades to this fork gets identical runtime behaviour unless it explicitly opts in. This makes the fork safe to adopt incrementally.

---

## No OpenTelemetry

The fork explicitly excludes OpenTelemetry (constraint C7). The decision is:

- Caeleste's observability stack is Prometheus + Loki, not an OTEL collector.
- Adding an OTEL exporter dependency would pull in a large dependency tree and require OTEL env-var handling that conflicts with the intentionally minimal `MCPO_*` namespace.
- Structured logs (`structlog`) plus Prometheus counters/histograms cover every diagnostic need that motivated the fork.

---

## Wave ordering

The seven implementation waves follow a strict dependency order designed to keep the gateway stable at every intermediate step:

| Wave | Rationale for ordering |
|------|------------------------|
| A (P0 compat fix) | Unblocks production. Must land first. |
| B (structlog + health) | Provides diagnostic signals before any lifecycle changes. |
| C (env expansion) | Makes config values reload-safe before route reconciliation touches them. |
| D (graceful reload) | Fixes the broken `unmount_servers()` and provides the core reload protocol that auth and plugins depend on. |
| E (auth providers) | Builds on reload/watchdog; replaces both static auth paths. |
| F (Prometheus) | Instruments the now-stable health, reload, auth, and tool paths. |
| G (plugin system) | Last, because plugins need stable lifecycle, auth, metrics, and reload hook semantics. |

---

## See also

- [Explanation: graceful reload design](graceful-reload-design.md)
- [Explanation: auth provider design](auth-provider-design.md)
- [Explanation: plugin system design](plugin-system-design.md)
- [docs/implementation/mcpo-fork-plan.md](../implementation/mcpo-fork-plan.md)
